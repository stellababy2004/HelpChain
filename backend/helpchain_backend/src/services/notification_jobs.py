import json
import logging
from datetime import timedelta

from sqlalchemy import and_, func, inspect, or_

from backend.extensions import db
from backend.models import NotificationJob, current_structure, utc_now

logger = logging.getLogger(__name__)

# Operational notifications are only actionable for 24 hours. Older queued
# jobs remain available for audit, but must never be delivered by the processor.
NOTIFICATION_MAX_AGE = timedelta(hours=24)


def _safe_json_dumps(payload: dict | None) -> str | None:
    if payload is None:
        return None
    try:
        return json.dumps(payload, ensure_ascii=False)
    except Exception:
        return json.dumps({"raw": str(payload)})


def _safe_json_loads(payload_text: str | None) -> dict:
    if not payload_text:
        return {}
    try:
        return json.loads(payload_text)
    except Exception:
        return {}


def _next_retry_delay(attempts: int) -> timedelta:
    # Exponential-ish backoff: 5m, 15m, 45m, 2h, 6h, 12h (cap)
    schedule_minutes = [5, 15, 45, 120, 360, 720]
    idx = max(0, min(attempts - 1, len(schedule_minutes) - 1))
    return timedelta(minutes=schedule_minutes[idx])


def _notification_jobs_table_available() -> bool:
    try:
        return "notification_jobs" in set(inspect(db.engine).get_table_names())
    except Exception:
        return False


def notification_job_bucket_filter(bucket: str):
    """Return the canonical operational bucket filter for NotificationJob rows."""
    bucket_value = (bucket or "").strip().lower()
    status_expr = func.lower(func.coalesce(NotificationJob.status, ""))
    attempts_expr = func.coalesce(NotificationJob.attempts, 0)

    # Dashboard/ops mapping:
    # pending = queued jobs that have not been attempted yet
    # retry = explicit retry rows or pending rows rescheduled after a failed attempt
    # failed = terminal delivery failures kept for operator diagnosis/retry
    if bucket_value == "pending":
        return and_(status_expr.in_(("pending", "queued")), attempts_expr <= 0)
    if bucket_value == "processing":
        return status_expr == "processing"
    if bucket_value == "retry":
        return or_(
            status_expr.in_(("retry", "scheduled_retry")),
            and_(status_expr.in_(("pending", "queued")), attempts_expr > 0),
        )
    if bucket_value == "failed":
        return status_expr.in_(("dead_letter", "failed"))
    if bucket_value == "sent":
        return status_expr.in_(("done", "sent"))
    return None


def notification_job_bucket_key(job: NotificationJob) -> str:
    status = ((getattr(job, "status", None) or "").strip().lower())
    attempts = int(getattr(job, "attempts", 0) or 0)
    if status in {"dead_letter", "failed"}:
        return "failed"
    if status in {"done", "sent"}:
        return "sent"
    if status == "processing":
        return "processing"
    if status in {"retry", "scheduled_retry"} or (
        status in {"pending", "queued"} and attempts > 0
    ):
        return "retry"
    return "pending"


def count_notification_job_buckets(query=None) -> dict[str, int]:
    base_query = query if query is not None else NotificationJob.query
    pending_count = base_query.filter(notification_job_bucket_filter("pending")).count()
    processing_count = base_query.filter(
        notification_job_bucket_filter("processing")
    ).count()
    retry_count = base_query.filter(notification_job_bucket_filter("retry")).count()
    failed_count = base_query.filter(notification_job_bucket_filter("failed")).count()
    sent_count = base_query.filter(notification_job_bucket_filter("sent")).count()

    return {
        "pending": pending_count,
        "processing": processing_count,
        "retry": retry_count,
        "failed": failed_count,
        "dead_letter": failed_count,
        "sent": sent_count,
        "done": sent_count,
    }


def _mark_job_done(job: NotificationJob) -> bool:
    now = utc_now()
    job.status = "done"
    job.sent_at = now
    job.processed_at = now
    job.locked_at = None
    job.last_error = None
    job.next_retry_at = None
    job.updated_at = now
    db.session.commit()
    return True


def _reschedule_job(job: NotificationJob, error_message: str) -> bool:
    now = utc_now()
    job.status = "pending"
    job.last_error = (error_message or "send_failed")[:512]
    job.next_retry_at = now + _next_retry_delay(int(job.attempts or 0))
    job.sent_at = None
    job.processed_at = None
    job.locked_at = None
    job.updated_at = now
    db.session.commit()
    return False


def _dead_letter_job(job: NotificationJob, error_message: str) -> bool:
    now = utc_now()
    job.status = "dead_letter"
    job.last_error = (error_message or "send_failed")[:512]
    job.next_retry_at = None
    job.sent_at = None
    job.processed_at = now
    job.locked_at = None
    job.updated_at = now
    db.session.commit()
    return False


def _deliver_email_without_job(
    *,
    recipient: str,
    subject: str | None,
    payload: dict | None,
    structure_id: int | None,
) -> tuple[None, bool]:
    payload = payload or {}
    template = payload.get("template")
    context = payload.get("context") or {}
    purpose = payload.get("purpose") or "generic"
    if not template:
        logger.error("[NOTIFY] direct email fallback missing template")
        return None, False

    from backend.mail_service import send_notification_email

    delivered = bool(
        send_notification_email(
            recipient,
            subject or "",
            template,
            context,
            purpose=purpose,
            structure_id=structure_id,
            force_sync=True,
        )
    )
    logger.info(
        "[NOTIFY] direct email fallback delivered=%s purpose=%s",
        delivered,
        purpose,
    )
    return None, delivered


def enqueue_notification(
    *,
    channel: str,
    event_type: str,
    recipient: str,
    subject: str | None = None,
    payload: dict | None = None,
    structure_id: int | None = None,
    max_attempts: int = 5,
    send_now: bool = False,
):
    if not recipient:
        raise ValueError("recipient is required")

    sid = structure_id
    if sid is None:
        try:
            s = current_structure()
            sid = getattr(s, "id", None)
        except Exception:
            sid = None

    if (channel or "email") == "email" and not _notification_jobs_table_available():
        logger.warning(
            "[NOTIFY] notification_jobs table unavailable; sending email directly"
        )
        return _deliver_email_without_job(
            recipient=recipient,
            subject=subject,
            payload=payload,
            structure_id=sid,
        )

    try:
        job = NotificationJob(
            channel=(channel or "email"),
            event_type=(event_type or "generic")[:64],
            recipient=recipient,
            subject=subject,
            payload_json=_safe_json_dumps(payload),
            status="pending",
            attempts=0,
            max_attempts=max_attempts,
            next_retry_at=utc_now(),
            locked_at=None,
            processed_at=None,
            structure_id=sid,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        db.session.add(job)
        db.session.commit()
    except Exception:
        db.session.rollback()
        logger.exception(
            "[NOTIFY] failed to persist notification job; falling back to direct delivery"
        )
        if (channel or "email") == "email":
            return _deliver_email_without_job(
                recipient=recipient,
                subject=subject,
                payload=payload,
                structure_id=sid,
            )
        raise

    delivered = deliver_notification_job(job)
    return job, delivered


def enqueue_email_notification(
    *,
    recipient: str,
    subject: str,
    template: str,
    context: dict | None = None,
    purpose: str | None = None,
    structure_id: int | None = None,
    max_attempts: int = 5,
    send_now: bool = False,
):
    payload = {
        "template": template,
        "context": context or {},
        "purpose": purpose or "generic",
    }
    return enqueue_notification(
        channel="email",
        event_type=purpose or "email",
        recipient=recipient,
        subject=subject,
        payload=payload,
        structure_id=structure_id,
        max_attempts=max_attempts,
        send_now=send_now,
    )


def deliver_notification_job(job: NotificationJob) -> bool:
    if not job:
        return False

    job.attempts = int(job.attempts or 0) + 1
    job.updated_at = utc_now()
    try:
        if job.channel != "email":
            _dead_letter_job(job, f"channel_not_supported:{job.channel}")
            logger.warning(
                "[NOTIFY] job=%s unsupported channel=%s",
                job.id,
                job.channel,
            )
            return False

        payload = _safe_json_loads(job.payload_json)
        template = payload.get("template")
        context = payload.get("context") or {}
        purpose = payload.get("purpose") or job.event_type or "generic"

        if not template:
            _dead_letter_job(job, "missing_template")
            logger.error("[NOTIFY] job=%s missing template", job.id)
            return False

        from backend.mail_service import send_notification_email

        ok = bool(
            send_notification_email(
                job.recipient,
                job.subject or "",
                template,
                context,
                purpose=purpose,
                structure_id=job.structure_id,
            )
        )
        if ok:
            _mark_job_done(job)
            logger.info("[NOTIFY] job=%s sent", job.id)
            return True

        if int(job.attempts or 0) < int(job.max_attempts or 0):
            _reschedule_job(job, "send_failed")
        else:
            _dead_letter_job(job, "send_failed")
        logger.error("[NOTIFY] job=%s send failed (attempt=%s)", job.id, job.attempts)
        return False
    except Exception as exc:
        db.session.rollback()
        try:
            if int(job.attempts or 0) < int(job.max_attempts or 0):
                _reschedule_job(job, "delivery_error")
            else:
                _dead_letter_job(job, "delivery_error")
        except Exception:
            db.session.rollback()
        logger.error(
            "[NOTIFY] job=%s delivery error | error_type=%s",
            job.id,
            type(exc).__name__,
        )
        return False


def process_pending_notifications(limit: int = 50) -> dict:
    logger.info(
        "[NOTIFY] queue processor running; scanning due notification jobs"
    )
    now = utc_now()
    stale_cutoff = now - NOTIFICATION_MAX_AGE
    jobs = (
        NotificationJob.query.filter(
            NotificationJob.status.in_(("pending", "retry")),
            NotificationJob.created_at.is_not(None),
            NotificationJob.created_at >= stale_cutoff,
            (NotificationJob.next_retry_at == None)  # noqa: E711
            | (NotificationJob.next_retry_at <= now),
        )
        .order_by(NotificationJob.created_at.asc())
        .limit(int(limit))
        .all()
    )

    stats = {"scanned": 0, "sent": 0, "failed": 0, "retried": 0}
    for job in jobs:
        stats["scanned"] += 1
        try:
            if (job.status or "").lower() not in {"pending", "retry"}:
                continue
            job.status = "processing"
            job.locked_at = utc_now()
            job.processed_at = None
            job.updated_at = utc_now()
            db.session.commit()
        except Exception:
            db.session.rollback()
            stats["failed"] += 1
            continue

        ok = deliver_notification_job(job)
        if ok:
            stats["sent"] += 1
        else:
            if job.status == "pending":
                stats["retried"] += 1
            else:
                stats["failed"] += 1
    return stats

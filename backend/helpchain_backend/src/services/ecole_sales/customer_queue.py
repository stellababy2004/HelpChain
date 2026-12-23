"""Private customer review queue. No CRM transfer or sending."""

import base64
import hashlib
import hmac
import json
from datetime import UTC, datetime, timedelta, timezone
from uuid import uuid4

from cryptography.fernet import Fernet
from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    MetaData,
    String,
    Table,
    Text,
    insert,
    select,
)
from sqlalchemy.exc import IntegrityError

from .customer_intake import prepare_customer_request

metadata = MetaData()

queue = Table(
    "ecole_customer_sales_queue",
    metadata,
    Column("request_id", String(32), primary_key=True),
    Column("digest", String(64), nullable=False, unique=True),
    Column("payload", Text, nullable=False),
    Column("status", String(24), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("retention_until", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "status IN ('REVIEW_REQUIRED','APPROVED','REJECTED')",
        name="ck_ecole_customer_review_status",
    ),
)


def enqueue(engine, payload, *, enabled=False, encryption_key=None, digest_key=None):
    if enabled is not True:
        raise ValueError("CUSTOMER_QUEUE_DISABLED")

    if engine.dialect.name not in ("sqlite", "postgresql"):
        raise ValueError("UNSUPPORTED_DATABASE")

    if not isinstance(encryption_key, bytes):
        raise ValueError("INVALID_ENCRYPTION_KEY")
    if not isinstance(digest_key, bytes) or len(digest_key) != 32:
        raise ValueError("INVALID_DIGEST_KEY")
    cipher = Fernet(encryption_key)
    if hmac.compare_digest(base64.urlsafe_b64decode(encryption_key), digest_key):
        raise ValueError("KEY_REUSE_FORBIDDEN")

    result = prepare_customer_request(payload)

    normalized = {
        "email": payload["email"].strip().lower(),
        "organization": payload["organization"].strip(),
        "language": payload["language"],
        "qualification": payload["qualification"],
        "contact_requested": True,
    }

    canonical = json.dumps(
        normalized,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hmac.new(digest_key, canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    request_id = uuid4().hex
    now = datetime.now(UTC)

    stored = json.dumps(
        {"request": normalized, "assessment": result},
        ensure_ascii=False,
        sort_keys=True,
    )

    try:
        with engine.begin() as conn:
            conn.execute(
                insert(queue).values(
                    request_id=request_id,
                    digest=digest,
                    payload=cipher.encrypt(stored.encode("utf-8")).decode("ascii"),
                    status="REVIEW_REQUIRED",
                    created_at=now,
                    retention_until=now + timedelta(days=30),
                )
            )
        created = True

    except IntegrityError:
        with engine.connect() as conn:
            existing = conn.execute(
                select(queue.c.request_id).where(
                    queue.c.digest == digest,
                    queue.c.retention_until > datetime.now(UTC),
                )
            ).scalar_one_or_none()

        if existing is None:
            raise

        request_id = existing
        created = False

    return {
        "request_id": request_id,
        "created": created,
        "human_review_required": True,
        "send_authorized": False,
        "crm_write_authorized": False,
    }


def purge_expired(engine, *, enabled=False, now=None):
    from sqlalchemy import delete

    if enabled is not True:
        raise ValueError("CUSTOMER_PURGE_DISABLED")

    if engine.dialect.name not in ("sqlite", "postgresql"):
        raise ValueError("UNSUPPORTED_DATABASE")

    now = datetime.now(UTC) if now is None else now

    if not isinstance(now, datetime) or now.utcoffset() is None:
        raise ValueError("INVALID_RETENTION_TIME")

    now = now.astimezone(UTC)

    with engine.begin() as conn:
        result = conn.execute(
            delete(queue)
            .where(queue.c.retention_until <= now)
            .returning(queue.c.request_id)
        )
        expired_ids = result.scalars().all()
        for request_id in expired_ids:
            conn.execute(
                delete(review_audit).where(review_audit.c.request_id == request_id)
            )
        deleted = len(expired_ids)

    return {"deleted": deleted}


from sqlalchemy import ForeignKey, Integer, update

review_audit = Table(
    "ecole_customer_sales_review_audit",
    metadata,
    Column("event_id", String(32), primary_key=True),
    Column(
        "request_id",
        String(32),
        ForeignKey(
            "ecole_customer_sales_queue.request_id",
            ondelete="CASCADE",
        ),
        nullable=False,
    ),
    Column("actor_id", Integer, nullable=False),
    Column("decision", String(24), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "decision IN ('APPROVED','REJECTED')",
        name="ck_ecole_customer_review_decision",
    ),
)


def review_request(engine, request_id, decision, actor_id, *, enabled=False):
    if enabled is not True:
        raise ValueError("CUSTOMER_REVIEW_DISABLED")

    if engine.dialect.name not in ("sqlite", "postgresql"):
        raise ValueError("UNSUPPORTED_DATABASE")

    if type(actor_id) is not int or actor_id <= 0:
        raise ValueError("INVALID_ACTOR")

    if decision not in ("APPROVED", "REJECTED"):
        raise ValueError("INVALID_DECISION")

    if (
        not isinstance(request_id, str)
        or len(request_id) != 32
        or any(c not in "0123456789abcdef" for c in request_id)
    ):
        raise ValueError("INVALID_REQUEST_ID")

    now = datetime.now(UTC)

    with engine.begin() as conn:
        result = conn.execute(
            update(queue)
            .where(
                queue.c.request_id == request_id,
                queue.c.status == "REVIEW_REQUIRED",
                queue.c.retention_until > now,
            )
            .values(status=decision)
        )

        if result.rowcount != 1:
            raise ValueError("REQUEST_NOT_REVIEWABLE")

        conn.execute(
            review_audit.insert().values(
                event_id=__import__("uuid").uuid4().hex,
                request_id=request_id,
                actor_id=actor_id,
                decision=decision,
                created_at=now,
            )
        )

    return {
        "request_id": request_id,
        "status": decision,
        "send_authorized": False,
        "crm_write_authorized": False,
    }


def read_customer_request(engine, request_id, *, enabled=False, encryption_key=None):
    import re

    from cryptography.fernet import InvalidToken

    if enabled is not True:
        raise ValueError("CUSTOMER_READ_DISABLED")

    if engine.dialect.name not in ("sqlite", "postgresql"):
        raise ValueError("UNSUPPORTED_DATABASE")

    if not isinstance(request_id, str) or not re.fullmatch(r"[0-9a-f]{32}", request_id):
        raise ValueError("INVALID_REQUEST_ID")

    if not isinstance(encryption_key, bytes):
        raise ValueError("INVALID_ENCRYPTION_KEY")

    try:
        cipher = Fernet(encryption_key)
    except (ValueError, TypeError):
        raise ValueError("INVALID_ENCRYPTION_KEY") from None

    with engine.connect() as conn:
        row = (
            conn.execute(
                select(
                    queue.c.request_id,
                    queue.c.status,
                    queue.c.payload,
                ).where(
                    queue.c.request_id == request_id,
                    queue.c.retention_until > datetime.now(UTC),
                )
            )
            .mappings()
            .one_or_none()
        )

    if row is None:
        raise ValueError("CUSTOMER_REQUEST_NOT_FOUND")

    try:
        stored = json.loads(cipher.decrypt(row["payload"].encode("ascii")))

        if not isinstance(stored, dict) or set(stored) != {"request", "assessment"}:
            raise ValueError("INVALID_PAYLOAD")

        assessment = prepare_customer_request(stored["request"])

        if assessment != stored["assessment"]:
            raise ValueError("ASSESSMENT_MISMATCH")

    except (
        InvalidToken,
        ValueError,
        TypeError,
        KeyError,
        UnicodeError,
        RecursionError,
    ):
        raise ValueError("CUSTOMER_PAYLOAD_UNAVAILABLE") from None

    return {
        "request_id": row["request_id"],
        "status": row["status"],
        "request": stored["request"],
        "assessment": assessment,
        "send_authorized": False,
        "crm_write_authorized": False,
    }

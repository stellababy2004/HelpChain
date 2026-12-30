"""Isolated parent portal. It never authenticates an admin, volunteer, or legacy user."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    render_template_string,
    request,
    session,
    url_for,
)
from flask_login import current_user
from sqlalchemy import and_, or_, update
from sqlalchemy.exc import IntegrityError

from backend.extensions import db, limiter
from backend.models import OrganizationLogo, Structure

from ..models import (
    AnnouncementRecipient,
    EventRecipient,
    ParentAccessToken,
    ParentContact,
    SchoolAnnouncement,
    SchoolClass,
    SchoolClassParentMembership,
    SchoolEvent,
    SchoolLesson,
    utc_now,
)
from ..models.parent_communication import SchoolEventClass
from ..models.school_lessons import SchoolLessonResource
from ..models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from ..models.school_teacher_event import SchoolTeacherClassEvent
from ..security_logging import log_security_event
from ..services.school_teacher_auth import issue_teacher_token
from .admin import (
    _admin_role_value,
    admin_required,
    admin_role_required,
    enforce_admin_mfa,
    enforce_admin_session_version,
)

parent_bp = Blueprint("parent_portal", __name__, url_prefix="/parents")
parent_admin_bp = Blueprint(
    "parent_communications", __name__, url_prefix="/admin/parent-communications"
)
TOKEN_TTL_HOURS = 24


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _parent_link_correlation(digest: str) -> str | None:
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode("utf-8")
    if not isinstance(key, bytes) or not key:
        return None

    payload = b"helpchain:parent-magic-link:correlation:v1\x00" + digest.encode("ascii")
    return hmac.new(key, payload, hashlib.sha256).hexdigest().upper()


def _as_utc(value):
    return (
        value.replace(tzinfo=UTC)
        if value is not None and value.tzinfo is None
        else value
    )


def _parent_id() -> int | None:
    value = session.get("parent_contact_id")
    return int(value) if str(value or "").isdigit() else None


def _parent_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        parent_id, structure_id = _parent_id(), session.get("parent_structure_id")
        if not parent_id or not structure_id:
            return redirect(url_for("parent_portal.parent_start"), code=303)
        contact = ParentContact.query.filter_by(
            id=parent_id,
            structure_id=int(structure_id),
            is_active=True,
            deleted_at=None,
        ).first()
        if contact is None:
            session.pop("parent_contact_id", None)
            session.pop("parent_structure_id", None)
            abort(403)
        return view(contact, *args, **kwargs)

    return wrapped


def _admin_structure_id() -> int:
    # The role decorators authorize the browser session, so only that same
    # administrator can supply the school scope.
    from ..admin_actor import resolve_session_admin_actor

    actor = resolve_session_admin_actor()
    if (
        not actor.is_authenticated
        or actor.admin_id != current_user.id
        or actor.role not in {"admin", "superadmin"}
        or not actor.structure_id
    ):
        abort(404)
    return int(actor.structure_id)


@parent_admin_bp.before_request
def _enforce_school_admin_session():
    if _admin_role_value() not in {"admin", "superadmin"}:
        return None
    response = enforce_admin_session_version(require_version=True)
    if response is not None:
        return response
    return enforce_admin_mfa()


def _issue_token(contact: ParentContact) -> str:
    raw = secrets.token_urlsafe(32)
    now = utc_now()
    ParentAccessToken.query.filter_by(
        parent_contact_id=contact.id, used_at=None
    ).update({"used_at": now}, synchronize_session=False)
    db.session.add(
        ParentAccessToken(
            parent_contact_id=contact.id,
            structure_id=contact.structure_id,
            token_hash=_hash(raw),
            expires_at=now + timedelta(hours=TOKEN_TTL_HOURS),
        )
    )
    return raw


def _queue_invitation(contact: ParentContact) -> bool:
    # Local/test safety is fail-closed: no external mail is sent unless explicitly enabled.
    if not current_app.config.get("PARENT_COMMUNICATION_EMAIL_ENABLED", False):
        current_app.logger.warning("Parent invitation suppressed: email disabled")
        return False
    allowed = {
        e.strip().lower()
        for e in str(
            current_app.config.get("PARENT_COMMUNICATION_EMAIL_ALLOWLIST") or ""
        ).split(",")
        if e.strip()
    }
    if contact.email.strip().lower() not in allowed:
        current_app.logger.warning(
            "Parent invitation suppressed: recipient not allowlisted"
        )
        return False
    from ..services.notification_jobs import enqueue_email_notification

    template = (
        "emails/parent_magic_link_bg.html"
        if contact.preferred_locale == "bg"
        else "emails/parent_magic_link_fr.html"
    )
    try:
        _, delivered = enqueue_email_notification(
            recipient=contact.email,
            subject="HelpChain",
            template=template,
            # The worker mints the opaque token after this payload is persisted.
            # Keep only non-secret routing/template metadata in the queue.
            context={
                "parent_contact_id": contact.id,
                "locale": contact.preferred_locale,
            },
            purpose="parent_access",
            structure_id=contact.structure_id,
        )
        current_app.logger.info(
            "Parent magic-link delivery attempted | outcome=%s",
            "accepted" if delivered else "not_accepted",
        )
        return bool(delivered)
    except Exception as exc:
        # Preserve the generic public response, but make operational failure
        # diagnosable without logging recipient, link, token, or provider data.
        current_app.logger.warning(
            "Parent magic-link delivery attempt failed | error_type=%s",
            type(exc).__name__,
        )
        return False


def _parent_locale(default="fr"):
    selected = request.args.get("lang", "").lower()
    if selected in ("bg", "fr"):
        session["parent_ui_locale"] = selected
    return (
        session.get("parent_ui_locale")
        if session.get("parent_ui_locale") in ("bg", "fr")
        else default
    )


@parent_bp.get("/")
def parent_start():
    if _parent_id() and session.get("parent_structure_id"):
        return redirect(url_for("parent_portal.parent_home"), code=303)
    bg = (
        _parent_locale(request.accept_languages.best_match(["bg", "fr"], default="fr"))
        == "bg"
    )
    return render_template(
        "parent_portal_start.html",
        bg=bg,
        title="Родителски портал" if bg else "Portail parents",
        subtitle=(
            "Сигурна връзка между училището и семейството."
            if bg
            else "Un lien sécurisé entre l’école et les familles."
        ),
    )


@parent_bp.get("/request-link/result")
def parent_request_result():
    bg = (
        _parent_locale(request.accept_languages.best_match(["bg", "fr"], default="fr"))
        == "bg"
    )
    message = (
        "Ако адресът е регистриран и изпращането е разрешено, ще получите нов линк."
        if bg
        else "Si cette adresse est enregistrée et autorisée, un nouveau lien vous sera envoyé."
    )
    return render_template("parent_portal_request_result.html", bg=bg, message=message)


@parent_bp.errorhandler(429)
def parent_rate_limited(error):
    """Explain the limit without revealing whether an email belongs to a parent."""
    bg = _parent_locale() == "bg"
    title = "Твърде много опити" if bg else "Trop de tentatives"
    message = (
        "Изпратихте твърде много заявки. Опитайте отново по-късно."
        if bg
        else "Vous avez effectué trop de demandes. Réessayez plus tard."
    )
    label = "Към началото" if bg else "Retour à l’accueil"
    html = render_template_string(
        """<!doctype html><html lang="{{ language }}"><head>
        <meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
        <title>{{ title }} – HelpChain École</title>
        <style>body{font-family:Arial,sans-serif;background:#f5f7fc;color:#17345f;
        margin:0;padding:24px}main{max-width:560px;margin:12vh auto;background:white;
        padding:32px;border-radius:16px;box-shadow:0 6px 24px #172f5215}
        p{line-height:1.6}a{color:#284bb8}</style></head>
        <body><main><h1>{{ title }}</h1><p>{{ message }}</p>
        <a href="{{ home }}">{{ label }}</a></main></body></html>""",
        language="bg" if bg else "fr",
        title=title,
        message=message,
        label=label,
        home=url_for("parent_portal.parent_start"),
    )
    response = make_response(html, 429)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Retry-After"] = str(getattr(error, "retry_after", None) or 3600)
    return response


@parent_bp.post("/request-link")
@limiter.limit("30 per hour")
def parent_request_link():
    """Privacy-preserving, rate-limited request for an existing parent's login link."""
    import re

    from flask import jsonify

    # Always return the same message, including for unknown or disabled addresses.
    bg = _parent_locale() == "bg"
    message = (
        "Ако адресът е регистриран и изпращането е разрешено, ще получите нов линк."
        if bg
        else "Si cette adresse est enregistrée et autorisée, un nouveau lien vous sera envoyé."
    )
    email = str(request.form.get("email") or "").strip().lower()
    enabled = current_app.config.get("PARENT_COMMUNICATION_SELF_SERVICE_ENABLED", False)
    allowed = {
        e.strip().lower()
        for e in str(
            current_app.config.get("PARENT_COMMUNICATION_EMAIL_ALLOWLIST") or ""
        ).split(",")
        if e.strip()
    }
    if (
        enabled
        and current_app.config.get("PARENT_COMMUNICATION_EMAIL_ENABLED", False)
        and email in allowed
        and len(email) <= 255
        and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)
    ):
        matches = (
            ParentContact.query.filter_by(email=email, is_active=True, deleted_at=None)
            .limit(2)
            .all()
        )
        # Do not choose an arbitrary school if an email belongs to multiple schools.
        contact = matches[0] if len(matches) == 1 else None
        if contact:
            # Only one request per address per 15 minutes; do not reveal result.
            last = (
                ParentAccessToken.query.filter_by(parent_contact_id=contact.id)
                .order_by(ParentAccessToken.id.desc())
                .first()
            )
            if not last or _as_utc(last.created_at) <= utc_now() - timedelta(
                minutes=15
            ):
                _queue_invitation(contact)
    return (
        render_template("parent_portal_request_result.html", bg=bg, message=message),
        200,
    )


@parent_bp.get("/access/<token>")
@limiter.limit("10 per minute")
def parent_consume(token: str):
    now, digest = utc_now(), _hash(token)
    link_id = _parent_link_correlation(digest)
    row = ParentAccessToken.query.filter_by(token_hash=digest).first()
    if not row or row.used_at is not None or _as_utc(row.expires_at) <= now:
        reason = (
            "not_found"
            if not row
            else "already_used" if row.used_at is not None else "expired"
        )
        log_security_event(
            "parent_magic_link_rejected",
            actor_type="anonymous",
            meta={"reason": reason, "link_correlation_id": link_id},
        )
        bg = _parent_locale() == "bg"
        return (
            render_template(
                "parent_portal_invalid.html",
                bg=bg,
                title="Невалиден или изтекъл линк" if bg else "Lien invalide ou expiré",
                subtitle="Защитен достъп" if bg else "Accès sécurisé",
            ),
            400,
        )
    claimed = (
        db.session.execute(
            update(ParentAccessToken)
            .where(
                ParentAccessToken.id == row.id,
                ParentAccessToken.used_at.is_(None),
                ParentAccessToken.expires_at > now,
            )
            .values(used_at=now)
            .execution_options(synchronize_session=False)
        ).rowcount
        == 1
    )
    if not claimed:
        db.session.rollback()
        log_security_event(
            "parent_magic_link_rejected",
            actor_type="anonymous",
            meta={
                "reason": "claim_conflict",
                "link_correlation_id": link_id,
            },
        )
        bg = _parent_locale() == "bg"
        return (
            render_template(
                "parent_portal_invalid.html",
                bg=bg,
                title="Невалиден или изтекъл линк" if bg else "Lien invalide ou expiré",
                subtitle="Защитен достъп" if bg else "Accès sécurisé",
            ),
            400,
        )
    contact = ParentContact.query.filter_by(
        id=row.parent_contact_id,
        structure_id=row.structure_id,
        is_active=True,
        deleted_at=None,
    ).first()
    if not contact:
        db.session.rollback()
        abort(403)
    contact.last_login_at = now
    db.session.commit()
    session.pop("admin_logged_in", None)
    session.pop("volunteer_id", None)
    session["parent_contact_id"] = contact.id
    session["parent_structure_id"] = contact.structure_id
    session["parent_authenticated"] = True
    session["parent_ui_locale"] = (
        contact.preferred_locale if contact.preferred_locale in ("bg", "fr") else "fr"
    )
    log_security_event(
        "parent_magic_link_consumed",
        actor_type="parent",
        meta={
            "structure_id": contact.structure_id,
            "reason": "success",
            "link_correlation_id": link_id,
        },
    )
    return redirect(url_for("parent_portal.parent_home"), code=303)


@parent_bp.get("/school-logo.png")
@_parent_required
def parent_school_logo(contact):
    logo = db.session.get(OrganizationLogo, contact.structure_id)
    if logo is None:
        abort(404)
    response = make_response(logo.png_data)
    response.headers["Content-Type"] = "image/png"
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


def _parent_event_access_filter(contact):
    """Class-scoped events require a *current* membership, even after RSVP."""
    member_event = (
        db.session.query(SchoolEventClass.event_id)
        .join(
            SchoolClassParentMembership,
            and_(
                SchoolClassParentMembership.class_id == SchoolEventClass.class_id,
                SchoolClassParentMembership.structure_id
                == SchoolEventClass.structure_id,
            ),
        )
        .filter(
            SchoolEventClass.structure_id == contact.structure_id,
            SchoolClassParentMembership.parent_contact_id == contact.id,
        )
    )
    return or_(
        SchoolEvent.audience_scope.is_distinct_from("classes"),
        SchoolEvent.id.in_(member_event),
    )


@parent_bp.get("/home")
@_parent_required
def parent_home(contact):
    announcements = (
        SchoolAnnouncement.query.join(AnnouncementRecipient)
        .filter(
            SchoolAnnouncement.structure_id == contact.structure_id,
            AnnouncementRecipient.parent_contact_id == contact.id,
        )
        .all()
    )
    events = (
        SchoolEvent.query.join(EventRecipient)
        .filter(
            SchoolEvent.structure_id == contact.structure_id,
            EventRecipient.parent_contact_id == contact.id,
            _parent_event_access_filter(contact),
        )
        .all()
    )
    messages = (
        db.session.query(SchoolAnnouncement, AnnouncementRecipient)
        .join(
            AnnouncementRecipient,
            AnnouncementRecipient.announcement_id == SchoolAnnouncement.id,
        )
        .filter(
            SchoolAnnouncement.structure_id == contact.structure_id,
            AnnouncementRecipient.parent_contact_id == contact.id,
        )
        .order_by(SchoolAnnouncement.published_at.desc())
        .all()
    )
    event_items = (
        db.session.query(SchoolEvent, EventRecipient)
        .join(EventRecipient, EventRecipient.event_id == SchoolEvent.id)
        .filter(
            SchoolEvent.structure_id == contact.structure_id,
            EventRecipient.parent_contact_id == contact.id,
            _parent_event_access_filter(contact),
        )
        .order_by(SchoolEvent.starts_at.asc())
        .all()
    )
    # Teacher events are class-scoped and read-only; never expose other classes or tenants.
    teacher_events = (
        SchoolTeacherClassEvent.query.join(
            SchoolClass, SchoolClass.id == SchoolTeacherClassEvent.class_id
        )
        .join(
            SchoolClassParentMembership,
            SchoolClassParentMembership.class_id == SchoolTeacherClassEvent.class_id,
        )
        .filter(
            SchoolTeacherClassEvent.structure_id == contact.structure_id,
            SchoolClass.structure_id == contact.structure_id,
            SchoolClassParentMembership.structure_id == contact.structure_id,
            SchoolClassParentMembership.parent_contact_id == contact.id,
        )
        .order_by(SchoolTeacherClassEvent.starts_at.asc())
        .all()
    )
    unread = sum(1 for _, recipient in messages if recipient.acknowledged_at is None)
    school = db.session.get(Structure, contact.structure_id)
    school_logo = db.session.get(OrganizationLogo, contact.structure_id) is not None
    return render_template(
        "parent_portal_home.html",
        bg=_parent_locale(contact.preferred_locale) == "bg",
        messages=messages,
        event_items=event_items,
        teacher_events=teacher_events,
        admin_event_local_time=lambda event: _as_utc(event.starts_at)
        .astimezone(ZoneInfo("Europe/Paris"))
        .strftime("%d.%m.%Y · %H:%M"),
        teacher_event_local_time=lambda event: _as_utc(event.starts_at)
        .astimezone(ZoneInfo("Europe/Paris"))
        .strftime("%d.%m.%Y %H:%M"),
        unread=unread,
        events=events,
        school_name=school.name if school else "",
        school_logo=school_logo,
    )


@parent_bp.get("/lessons")
@_parent_required
def parent_lessons(contact):
    lessons = (
        SchoolLesson.query.join(
            SchoolClassParentMembership,
            SchoolClassParentMembership.class_id == SchoolLesson.class_id,
        )
        .join(SchoolClass, SchoolClass.id == SchoolLesson.class_id)
        .filter(
            SchoolLesson.structure_id == contact.structure_id,
            SchoolClass.structure_id == contact.structure_id,
            SchoolClassParentMembership.structure_id == contact.structure_id,
            SchoolClassParentMembership.parent_contact_id == contact.id,
            SchoolLesson.published_at.isnot(None),
        )
        .order_by(SchoolLesson.lesson_date.desc(), SchoolLesson.id.desc())
        .limit(100)
        .all()
    )
    resource_rows = (
        SchoolLessonResource.query.filter(
            SchoolLessonResource.lesson_id.in_([item.id for item in lessons])
        ).all()
        if lessons
        else []
    )
    resources_by_lesson = {}
    for item in resource_rows:
        resources_by_lesson.setdefault(item.lesson_id, []).append(item)
    from ..models.school_private_file import SchoolPrivateLessonFile

    file_rows = (
        SchoolPrivateLessonFile.query.filter(
            SchoolPrivateLessonFile.structure_id == contact.structure_id,
            SchoolPrivateLessonFile.lesson_id.in_([item.id for item in lessons]),
        ).all()
        if lessons
        else []
    )
    files_by_lesson = {}
    for item in file_rows:
        files_by_lesson.setdefault(item.lesson_id, []).append(item)
    return render_template(
        "school_lessons_parent.html",
        lessons=lessons,
        resources_by_lesson=resources_by_lesson,
        files_by_lesson=files_by_lesson,
        bg=_parent_locale(contact.preferred_locale) == "bg",
    )


@parent_bp.post("/announcements/<int:announcement_id>/ack")
@_parent_required
def ack(contact, announcement_id):
    recipient = (
        AnnouncementRecipient.query.join(SchoolAnnouncement)
        .filter(
            AnnouncementRecipient.announcement_id == announcement_id,
            AnnouncementRecipient.parent_contact_id == contact.id,
            SchoolAnnouncement.structure_id == contact.structure_id,
        )
        .first_or_404()
    )
    if recipient.acknowledged_at is None:
        recipient.acknowledged_at = utc_now()
        db.session.commit()
    return redirect(url_for("parent_portal.parent_home"), code=303)


@parent_bp.post("/events/<int:event_id>/rsvp")
@_parent_required
def rsvp(contact, event_id):
    response = request.form.get("response")
    if response not in {"yes", "no"}:
        abort(400)
    recipient = (
        EventRecipient.query.join(SchoolEvent)
        .filter(
            EventRecipient.event_id == event_id,
            EventRecipient.parent_contact_id == contact.id,
            SchoolEvent.structure_id == contact.structure_id,
            _parent_event_access_filter(contact),
        )
        .first_or_404()
    )
    recipient.response, recipient.responded_at = response, utc_now()
    db.session.commit()
    return redirect(url_for("parent_portal.parent_home"), code=303)


@parent_bp.post("/logout")
@_parent_required
def parent_logout(contact):
    for key in ("parent_contact_id", "parent_structure_id", "parent_authenticated"):
        session.pop(key, None)
    return redirect(url_for("parent_portal.parent_start"), code=303)


@parent_admin_bp.get("/")
@admin_required
@admin_role_required("admin", "superadmin")
def admin_index():
    sid = _admin_structure_id()
    contacts = (
        ParentContact.query.filter_by(structure_id=sid, deleted_at=None)
        .order_by(ParentContact.id.desc())
        .all()
    )
    bg = _parent_locale() == "bg"
    school = db.session.get(Structure, sid)
    # Tenant-scoped event responses; only the school's authorized admins see emails.
    events = (
        SchoolEvent.query.filter_by(structure_id=sid)
        .order_by(SchoolEvent.starts_at.desc(), SchoolEvent.id.desc())
        .limit(50)
        .all()
    )
    event_ids = [event.id for event in events]
    response_rows = (
        db.session.query(EventRecipient, ParentContact)
        .join(ParentContact, ParentContact.id == EventRecipient.parent_contact_id)
        .filter(
            EventRecipient.event_id.in_(event_ids), ParentContact.structure_id == sid
        )
        .order_by(ParentContact.email.asc())
        .all()
        if event_ids
        else []
    )
    event_responses = {event.id: [] for event in events}
    for recipient, contact in response_rows:
        event_responses[recipient.event_id].append((contact.email, recipient.response))
    classes = (
        SchoolClass.query.filter_by(structure_id=sid).order_by(SchoolClass.name).all()
    )
    return render_template(
        "parent_portal_admin.html",
        contacts=contacts,
        classes=classes,
        events=events,
        event_responses=event_responses,
        bg=bg,
        school_name=school.name if school else "",
        title="Комуникация с родители" if bg else "Communication parents",
        subtitle=(
            "Управление на училищните съобщения и събития."
            if bg
            else "Espace de gestion réservé à l’établissement."
        ),
    )


@parent_admin_bp.post("/contacts")
@admin_required
@admin_role_required("admin", "superadmin")
@limiter.limit("20 per hour")
def create_contact():
    sid = _admin_structure_id()
    email = (request.form.get("email") or "").strip().lower()
    locale = request.form.get("locale") or "fr"
    if not email or len(email) > 255 or locale not in {"fr", "bg"}:
        abort(400)
    contact = ParentContact.query.filter_by(structure_id=sid, email=email).first()
    if contact is None:
        contact = ParentContact(structure_id=sid, email=email, preferred_locale=locale)
        db.session.add(contact)
    else:
        contact.is_active, contact.deleted_at, contact.preferred_locale = (
            True,
            None,
            locale,
        )
    db.session.commit()
    delivered = _queue_invitation(contact)
    log_security_event(
        "parent_contact_invited", actor_type="admin", meta={"structure_id": sid}
    )
    if delivered:
        flash(
            (
                "Имейлът е приет за изпращане."
                if _parent_locale() == "bg"
                else "E-mail accepté pour envoi."
            ),
            "success",
        )
    else:
        flash(
            (
                "Поканата е създадена, но имейлът не е изпратен. Проверете настройките за изпращане."
                if _parent_locale() == "bg"
                else "Invitation créée, mais l'e-mail n'a pas été envoyé. Vérifiez la configuration d'envoi."
            ),
            "warning",
        )
    return redirect(url_for("parent_communications.admin_index"), code=303)


@parent_admin_bp.post("/contacts/<int:contact_id>/invite")
@admin_required
@admin_role_required("admin", "superadmin")
@limiter.limit("20 per hour")
def invite_contact(contact_id):
    sid = _admin_structure_id()
    contact = ParentContact.query.filter_by(
        id=contact_id, structure_id=sid, is_active=True, deleted_at=None
    ).first_or_404()
    bg = _parent_locale() == "bg"
    last = (
        ParentAccessToken.query.filter_by(
            parent_contact_id=contact.id, structure_id=sid
        )
        .order_by(ParentAccessToken.id.desc())
        .first()
    )
    if last and _as_utc(last.created_at) > utc_now() - timedelta(minutes=15):
        flash(
            (
                "Изчакайте 15 минути между поканите."
                if bg
                else "Patientez 15 minutes entre deux invitations."
            ),
            "warning",
        )
    else:
        delivered = _queue_invitation(contact)
        log_security_event(
            "parent_contact_invited", actor_type="admin", meta={"structure_id": sid}
        )
        if delivered:
            flash(
                "Имейлът е приет за изпращане." if bg else "E-mail accepté pour envoi.",
                "success",
            )
        else:
            flash(
                (
                    "Изпращането не е потвърдено. Проверете настройките и доставката."
                    if bg
                    else "Envoi non confirmé. Vérifiez la configuration et la livraison."
                ),
                "warning",
            )
    return redirect(url_for("parent_communications.admin_index"), code=303)


@parent_admin_bp.post("/contacts/<int:contact_id>/delete")
@admin_required
@admin_role_required("admin", "superadmin")
def delete_contact(contact_id):
    sid = _admin_structure_id()
    contact = ParentContact.query.filter_by(
        id=contact_id, structure_id=sid, deleted_at=None
    ).first_or_404()
    contact.is_active, contact.deleted_at, contact.retention_until = (
        False,
        utc_now(),
        utc_now() + timedelta(days=30),
    )
    db.session.commit()
    log_security_event(
        "parent_contact_deactivated", actor_type="admin", meta={"structure_id": sid}
    )
    return redirect(url_for("parent_communications.admin_index"), code=303)


def _selected_contacts(sid: int):
    raw_ids = request.form.getlist("parent_contact_id")
    ids = [int(value) for value in raw_ids if value.isdigit()]
    return ParentContact.query.filter(
        ParentContact.structure_id == sid,
        ParentContact.id.in_(ids),
        ParentContact.is_active.is_(True),
        ParentContact.deleted_at.is_(None),
    ).all()


def _flash_parent_email_queue_result(queued: int, recipients: int) -> None:
    """Report enqueue only; never claim that a message was delivered."""
    bg = _parent_locale() == "bg"
    if queued == 0:
        message = (
            "Email notifications were not queued. Check settings and allowlist."
            if bg
            else "Aucun e-mail mis en file d'attente. Verifiez la configuration et la liste autorisee."
        )
        category = "warning"
    else:
        message = (
            f"Emails queued: {queued}/{recipients}. Delivery not confirmed."
            if bg
            else f"E-mails en attente : {queued}/{recipients}. Livraison non confirmee."
        )
        category = "success" if queued == recipients else "warning"
    flash(message, category)


@parent_admin_bp.post("/announcements")
@admin_required
@admin_role_required("admin", "superadmin")
def create_announcement():
    sid = _admin_structure_id()
    title = (request.form.get("title") or "").strip()
    body = (request.form.get("body") or "").strip()
    if not title or not body or len(title) > 200:
        abort(400)
    recipients = _selected_contacts(sid)
    if not recipients:
        abort(400)
    announcement = SchoolAnnouncement(
        structure_id=sid, created_by_admin_id=current_user.id, title=title, body=body
    )
    db.session.add(announcement)
    db.session.flush()
    for contact in recipients:
        db.session.add(
            AnnouncementRecipient(
                announcement_id=announcement.id, parent_contact_id=contact.id
            )
        )
    db.session.commit()
    log_security_event(
        "school_announcement_published",
        actor_type="admin",
        meta={"structure_id": sid, "recipient_count": len(recipients)},
    )
    from ..services.parent_email_notifications import notify_parent_contacts

    school = db.session.get(Structure, sid)
    queued = notify_parent_contacts(
        recipients,
        kind="announcement",
        school_name=school.name if school else "HelpChain",
    )
    _flash_parent_email_queue_result(queued, len(recipients))
    flash(
        (
            "Съобщението е публикувано."
            if _parent_locale() == "bg"
            else "Annonce publiée."
        ),
        "success",
    )
    return redirect(url_for("parent_communications.admin_index"), code=303)


@parent_admin_bp.post("/events")
@admin_required
@admin_role_required("admin", "superadmin")
def create_event():
    sid = _admin_structure_id()
    title = (request.form.get("title") or "").strip()
    starts_raw = (request.form.get("starts_at") or "").strip()
    if not title or len(title) > 200:
        abort(400)
    try:
        starts_at = datetime.fromisoformat(starts_raw)
        if starts_at.tzinfo is None:
            paris = ZoneInfo("Europe/Paris")
            local = starts_at.replace(tzinfo=paris)
            if (
                local.astimezone(UTC).astimezone(paris).replace(tzinfo=None)
                != starts_at
            ):
                abort(400)
            starts_at = local.astimezone(UTC)
        else:
            starts_at = starts_at.astimezone(UTC)
    except ValueError:
        abort(400)
    scope = request.form.get("audience_scope", "legacy")
    if scope not in {"legacy", "school", "classes"}:
        abort(400)
    class_ids = set()
    if scope == "classes":
        raw = request.form.getlist("class_id")
        if not raw or any(not item.isdigit() for item in raw):
            abort(400)
        class_ids = {int(item) for item in raw}
        valid = {
            item.id
            for item in SchoolClass.query.filter(
                SchoolClass.structure_id == sid, SchoolClass.id.in_(class_ids)
            ).all()
        }
        if class_ids != valid:
            abort(400)
        member_ids = {
            m.parent_contact_id
            for m in SchoolClassParentMembership.query.filter(
                SchoolClassParentMembership.structure_id == sid,
                SchoolClassParentMembership.class_id.in_(class_ids),
            ).all()
        }
        recipients = ParentContact.query.filter(
            ParentContact.structure_id == sid,
            ParentContact.id.in_(member_ids),
            ParentContact.is_active.is_(True),
            ParentContact.deleted_at.is_(None),
        ).all()
    elif scope == "school":
        recipients = ParentContact.query.filter_by(
            structure_id=sid, is_active=True, deleted_at=None
        ).all()
    else:
        recipients = _selected_contacts(sid)
    if not recipients and scope == "legacy":
        abort(400)
    event = SchoolEvent(
        structure_id=sid,
        created_by_admin_id=current_user.id,
        title=title,
        description=(request.form.get("description") or "").strip() or None,
        starts_at=starts_at,
        audience_scope=None if scope == "legacy" else scope,
    )
    db.session.add(event)
    db.session.flush()
    for class_id in class_ids:
        db.session.add(
            SchoolEventClass(structure_id=sid, event_id=event.id, class_id=class_id)
        )
    for contact in recipients:
        db.session.add(EventRecipient(event_id=event.id, parent_contact_id=contact.id))
    db.session.commit()
    log_security_event(
        "school_event_published",
        actor_type="admin",
        meta={"structure_id": sid, "recipient_count": len(recipients)},
    )
    from ..services.parent_email_notifications import notify_parent_contacts

    school = db.session.get(Structure, sid)
    queued = notify_parent_contacts(
        recipients, kind="event", school_name=school.name if school else "HelpChain"
    )
    _flash_parent_email_queue_result(queued, len(recipients))
    flash(
        "Събитието е публикувано." if _parent_locale() == "bg" else "Événement publié.",
        "success",
    )
    return redirect(url_for("parent_communications.admin_index"), code=303)


@parent_admin_bp.get("/lessons")
@admin_required
@admin_role_required("admin", "superadmin")
def school_lessons_index():
    sid = _admin_structure_id()
    classes = (
        SchoolClass.query.filter_by(structure_id=sid).order_by(SchoolClass.name).all()
    )
    lessons = (
        SchoolLesson.query.filter_by(structure_id=sid)
        .order_by(SchoolLesson.lesson_date.desc(), SchoolLesson.id.desc())
        .limit(100)
        .all()
    )
    from ..models.school_private_file import SchoolPrivateLessonFile

    protected_lesson_ids = {
        row.lesson_id
        for row in SchoolPrivateLessonFile.query.filter_by(structure_id=sid)
        .with_entities(SchoolPrivateLessonFile.lesson_id)
        .all()
    }
    from ..models.school_file_deletion import SchoolFileDeletion

    pending_cleanup_count = SchoolFileDeletion.query.filter(
        SchoolFileDeletion.structure_id == sid,
        SchoolFileDeletion.status.in_(("pending", "retry", "processing")),
    ).count()
    bg = _parent_locale() == "bg"
    parents = (
        ParentContact.query.filter_by(structure_id=sid, is_active=True, deleted_at=None)
        .order_by(ParentContact.email)
        .all()
    )
    memberships = SchoolClassParentMembership.query.filter_by(structure_id=sid).all()
    parent_emails = {p.id: p for p in parents}
    class_names = {c.id: c.name for c in classes}
    linked_parents = [
        (m.id, class_names[m.class_id], parent_emails[m.parent_contact_id])
        for m in memberships
        if m.class_id in class_names and m.parent_contact_id in parent_emails
    ]
    teachers = (
        SchoolTeacher.query.filter_by(structure_id=sid)
        .order_by(SchoolTeacher.display_name)
        .all()
    )
    grants = SchoolTeacherClassGrant.query.filter_by(structure_id=sid).all()
    teacher_names = {teacher.id: teacher.display_name for teacher in teachers}
    linked_teachers = [
        (grant.id, teacher_names[grant.teacher_id], class_names[grant.class_id])
        for grant in grants
        if grant.teacher_id in teacher_names and grant.class_id in class_names
    ]
    return render_template(
        "school_lessons_admin.html",
        classes=classes,
        occupied_class_ids={c.id for c in classes if _class_has_dependencies(c.id)},
        lessons=lessons,
        protected_lesson_ids=protected_lesson_ids,
        pending_cleanup_count=pending_cleanup_count,
        school_cleanup_enabled=(
            __import__("os").getenv("HC_ECOLE_STAGING") == "1"
            and __import__("os").getenv("SCHOOL_FILE_CLEANUP_ENABLED") == "true"
        ),
        parents=parents,
        bg=bg,
        linked_parents=linked_parents,
        teachers=teachers,
        teacher_activity_utc=lambda value: (
            _as_utc(value).astimezone(UTC).strftime("%d.%m.%Y %H:%M UTC")
            if value is not None
            else None
        ),
        linked_teachers=linked_teachers,
    )


@parent_admin_bp.post("/lessons/teachers")
@admin_required
@admin_role_required("admin", "superadmin")
def school_teacher_create():
    sid = _admin_structure_id()
    email = (request.form.get("email") or "").strip().lower()
    name = (request.form.get("display_name") or "").strip()
    if not name or len(name) > 160 or not email or len(email) > 254 or "@" not in email:
        abort(400)
    if SchoolTeacher.query.filter_by(structure_id=sid, email=email).first():
        abort(409)
    # Provisioning does not authenticate or activate a teacher.
    db.session.add(
        SchoolTeacher(structure_id=sid, email=email, display_name=name, is_active=False)
    )
    db.session.commit()
    log_security_event(
        "school_teacher_created_inactive",
        actor_type="admin",
        meta={"structure_id": sid},
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/teachers/<int:teacher_id>/activate")
@admin_required
@admin_role_required("admin", "superadmin")
def school_teacher_activate(teacher_id):
    sid = _admin_structure_id()
    teacher = SchoolTeacher.query.filter_by(
        id=teacher_id, structure_id=sid
    ).first_or_404()
    if not SchoolTeacherClassGrant.query.filter_by(
        teacher_id=teacher.id, structure_id=sid
    ).first():
        abort(409)
    teacher.is_active = True
    db.session.commit()
    log_security_event(
        "school_teacher_activated", actor_type="admin", meta={"structure_id": sid}
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/teachers/<int:teacher_id>/deactivate")
@admin_required
@admin_role_required("admin", "superadmin")
def school_teacher_deactivate(teacher_id):
    sid = _admin_structure_id()
    teacher = SchoolTeacher.query.filter_by(
        id=teacher_id, structure_id=sid
    ).first_or_404()
    teacher.is_active = False
    from ..models.school_teacher import SchoolTeacherAccessToken

    SchoolTeacherAccessToken.query.filter_by(
        structure_id=sid, teacher_id=teacher.id, used_at=None
    ).update({"used_at": utc_now()}, synchronize_session=False)
    db.session.commit()
    log_security_event(
        "school_teacher_deactivated", actor_type="admin", meta={"structure_id": sid}
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/teachers/<int:teacher_id>/invite")
@admin_required
@admin_role_required("admin", "superadmin")
@limiter.limit("5 per hour")
def school_teacher_invite(teacher_id):
    sid = _admin_structure_id()
    teacher = SchoolTeacher.query.filter_by(
        id=teacher_id, structure_id=sid, is_active=True
    ).first_or_404()
    if not SchoolTeacherClassGrant.query.filter_by(
        teacher_id=teacher.id, structure_id=sid
    ).first():
        abort(409)
    # Independent teacher-specific controls. Disabled unless explicitly configured.
    if not current_app.config.get("SCHOOL_TEACHER_INVITATIONS_ENABLED", False):
        abort(403)
    allowed = {
        e.strip().lower()
        for e in str(
            current_app.config.get("SCHOOL_TEACHER_EMAIL_ALLOWLIST") or ""
        ).split(",")
        if e.strip()
    }
    if teacher.email.strip().lower() not in allowed:
        abort(403)
    from ..models.school_teacher import SchoolTeacherAccessToken

    last = (
        SchoolTeacherAccessToken.query.filter_by(
            structure_id=sid, teacher_id=teacher.id
        )
        .order_by(SchoolTeacherAccessToken.id.desc())
        .first()
    )
    if last and _as_utc(last.created_at) > utc_now() - timedelta(minutes=15):
        abort(429)
    raw = issue_teacher_token(structure_id=sid, teacher_id=teacher.id)
    if not raw:
        abort(403)
    # Never persist raw authentication links in notification_jobs.payload_json.
    from backend.mail_service import send_notification_email

    sent = send_notification_email(
        teacher.email,
        "HelpChain École — Accès enseignant / Учителски достъп",
        "emails/school_teacher_magic_link.html",
        {
            "teacher_name": teacher.display_name,
            "teacher_link": url_for(
                "school_teacher_portal.teacher_consume", token=raw, _external=True
            ),
        },
        purpose="school_teacher_access",
        structure_id=sid,
        require_actual_delivery=True,
        structured_result=True,
    )
    if sent == "not_accepted":
        from ..models.school_teacher import SchoolTeacherAccessToken

        SchoolTeacherAccessToken.query.filter_by(
            structure_id=sid, teacher_id=teacher.id, used_at=None
        ).update({"used_at": utc_now()}, synchronize_session=False)
        db.session.commit()
        abort(503)
    if sent == "accepted":
        teacher.last_invitation_sent_at = utc_now()
        db.session.commit()
    log_security_event(
        (
            "school_teacher_invitation_sent"
            if sent == "accepted"
            else "school_teacher_invitation_ambiguous"
        ),
        actor_type="admin",
        meta={"structure_id": sid},
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/teachers/grants")
@admin_required
@admin_role_required("admin", "superadmin")
def school_teacher_grant():
    sid = _admin_structure_id()
    teacher_id = request.form.get("teacher_id", type=int)
    class_id = request.form.get("class_id", type=int)
    if not teacher_id or not class_id:
        abort(400)
    teacher = SchoolTeacher.query.filter_by(
        id=teacher_id, structure_id=sid
    ).first_or_404()
    school_class = SchoolClass.query.filter_by(
        id=class_id, structure_id=sid
    ).first_or_404()
    if not SchoolTeacherClassGrant.query.filter_by(
        structure_id=sid, teacher_id=teacher.id, class_id=school_class.id
    ).first():
        db.session.add(
            SchoolTeacherClassGrant(
                structure_id=sid, teacher_id=teacher.id, class_id=school_class.id
            )
        )
        db.session.commit()
        log_security_event(
            "school_teacher_class_granted",
            actor_type="admin",
            meta={"structure_id": sid},
        )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/teachers/grants/<int:grant_id>/revoke")
@admin_required
@admin_role_required("admin", "superadmin")
def school_teacher_revoke(grant_id):
    sid = _admin_structure_id()
    grant = SchoolTeacherClassGrant.query.filter_by(
        id=grant_id, structure_id=sid
    ).first_or_404()
    SchoolTeacher.query.filter_by(id=grant.teacher_id, structure_id=sid).first_or_404()
    SchoolClass.query.filter_by(id=grant.class_id, structure_id=sid).first_or_404()
    db.session.delete(grant)
    db.session.commit()
    log_security_event(
        "school_teacher_class_revoked", actor_type="admin", meta={"structure_id": sid}
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/classes")
@admin_required
@admin_role_required("admin", "superadmin")
def school_class_create():
    sid = _admin_structure_id()
    name = (request.form.get("name") or "").strip()
    if not name or len(name) > 120:
        abort(400)
    if SchoolClass.query.filter_by(structure_id=sid, name=name).first():
        abort(409)
    db.session.add(SchoolClass(structure_id=sid, name=name))
    db.session.commit()
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


def _class_has_dependencies(class_id):
    from ..models.school_gallery import SchoolGalleryAlbum

    return any(
        model.query.filter_by(class_id=class_id).first() is not None
        for model in (
            SchoolLesson,
            SchoolClassParentMembership,
            SchoolTeacherClassGrant,
            SchoolTeacherClassEvent,
            SchoolEventClass,
            SchoolGalleryAlbum,
        )
    )


@parent_admin_bp.post("/lessons/classes/<int:class_id>/rename")
@admin_required
@admin_role_required("admin", "superadmin")
def school_class_rename(class_id):
    sid = _admin_structure_id()
    school_class = (
        SchoolClass.query.filter_by(id=class_id, structure_id=sid)
        .with_for_update()
        .first_or_404()
    )
    name = (request.form.get("name") or "").strip()
    if not name or len(name) > 120 or any(ord(c) < 32 for c in name):
        abort(400)
    if SchoolClass.query.filter(
        SchoolClass.structure_id == sid,
        SchoolClass.name == name,
        SchoolClass.id != class_id,
    ).first():
        abort(409)
    school_class.name = name
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409)
    return redirect(
        url_for("parent_communications.school_lessons_index", _anchor="school-classes"),
        code=303,
    )


@parent_admin_bp.post("/lessons/classes/<int:class_id>/delete")
@admin_required
@admin_role_required("admin", "superadmin")
def school_class_delete(class_id):
    sid = _admin_structure_id()
    school_class = (
        SchoolClass.query.filter_by(id=class_id, structure_id=sid)
        .with_for_update()
        .first_or_404()
    )
    if request.form.get("confirm_delete") != "yes":
        abort(400)
    if _class_has_dependencies(school_class.id):
        abort(409)
    db.session.delete(school_class)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        abort(409)
    log_security_event(
        "school_class_deleted", actor_type="admin", meta={"structure_id": sid}
    )
    return redirect(
        url_for("parent_communications.school_lessons_index", _anchor="school-classes"),
        code=303,
    )


@parent_admin_bp.post("/lessons/create")
@admin_required
@admin_role_required("admin", "superadmin")
def school_lesson_create():
    sid = _admin_structure_id()
    title = (request.form.get("title") or "").strip()
    subject = (request.form.get("subject") or "").strip()
    class_id = request.form.get("class_id", type=int)
    if (
        not title
        or not subject
        or len(title) > 200
        or len(subject) > 120
        or not class_id
    ):
        abort(400)
    school_class = SchoolClass.query.filter_by(
        id=class_id, structure_id=sid
    ).first_or_404()
    try:
        lesson_date = datetime.strptime(
            request.form.get("lesson_date", ""), "%Y-%m-%d"
        ).date()
    except ValueError:
        abort(400)
    summary = (request.form.get("summary") or "").strip()
    homework = (request.form.get("homework") or "").strip()
    if len(summary) > 10000 or len(homework) > 10000:
        abort(400)
    lesson = SchoolLesson(
        structure_id=sid,
        class_id=school_class.id,
        created_by_admin_id=current_user.id,
        subject=subject,
        title=title,
        summary=summary or None,
        homework=homework or None,
        lesson_date=lesson_date,
    )
    db.session.add(lesson)
    db.session.commit()
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/memberships")
@admin_required
@admin_role_required("admin", "superadmin")
def school_membership_add():
    sid = _admin_structure_id()
    class_id = request.form.get("class_id", type=int)
    parent_id = request.form.get("parent_contact_id", type=int)
    if not class_id or not parent_id:
        abort(400)
    school_class = SchoolClass.query.filter_by(
        id=class_id, structure_id=sid
    ).first_or_404()
    parent = ParentContact.query.filter_by(
        id=parent_id, structure_id=sid, is_active=True, deleted_at=None
    ).first_or_404()
    existing = SchoolClassParentMembership.query.filter_by(
        structure_id=sid, class_id=school_class.id, parent_contact_id=parent.id
    ).first()
    if not existing:
        db.session.add(
            SchoolClassParentMembership(
                structure_id=sid, class_id=school_class.id, parent_contact_id=parent.id
            )
        )
        db.session.commit()
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/memberships/<int:membership_id>/remove")
@admin_required
@admin_role_required("admin", "superadmin")
def school_membership_remove(membership_id):
    sid = _admin_structure_id()
    membership = SchoolClassParentMembership.query.filter_by(
        id=membership_id, structure_id=sid
    ).first_or_404()
    db.session.delete(membership)
    db.session.commit()
    log_security_event(
        "school_parent_membership_removed",
        actor_type="admin",
        meta={"structure_id": sid, "class_id": membership.class_id},
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/cleanup/retry")
@admin_required
@admin_role_required("admin", "superadmin")
def school_lesson_cleanup_retry():
    """Explicit tenant-scoped retry of due orphaned PDFs; never bypass gates."""
    import os

    if not (
        os.getenv("HC_ECOLE_STAGING") == "1"
        and os.getenv("SCHOOL_FILE_CLEANUP_ENABLED") == "true"
    ):
        abort(403)
    sid = _admin_structure_id()
    from ..services.school_file_deletions import process_school_file_deletions

    stats = process_school_file_deletions(limit=25, structure_id=sid)
    log_security_event(
        "school_pdf_cleanup_retried",
        actor_type="admin",
        meta={"structure_id": sid, **stats},
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/<int:lesson_id>/delete")
@admin_required
@admin_role_required("admin", "superadmin")
def school_lesson_delete(lesson_id):
    """Delete an unfiled school lesson; reject private-file lessons."""
    from ..models.school_private_file import SchoolPrivateLessonFile

    sid = _admin_structure_id()
    lesson = SchoolLesson.query.filter_by(id=lesson_id, structure_id=sid).first_or_404()
    SchoolClass.query.filter_by(id=lesson.class_id, structure_id=sid).first_or_404()
    files = SchoolPrivateLessonFile.query.filter_by(
        structure_id=sid, lesson_id=lesson.id
    ).all()
    # Keep deletion blocked until a school-specific cleanup runner is enabled.
    import os

    if files and not (
        os.getenv("HC_ECOLE_STAGING") == "1"
        and os.getenv("SCHOOL_FILE_CLEANUP_ENABLED") == "true"
    ):
        abort(409, description="PDF cleanup worker is not active")
    if files:
        from ..models.school_file_deletion import SchoolFileDeletion
        from ..models.school_lesson_annotation import (
            SchoolLessonAnnotation,
            SchoolTeacherLessonAnnotation,
        )
        from ..services.school_object_storage import validate_private_object_key

        for item in files:
            validate_private_object_key(
                structure_id=sid, lesson_id=lesson.id, key=item.object_key
            )
            db.session.add(
                SchoolFileDeletion(
                    structure_id=sid, lesson_id=lesson.id, object_key=item.object_key
                )
            )
            SchoolLessonAnnotation.query.filter_by(
                structure_id=sid, lesson_file_id=item.id
            ).delete(synchronize_session=False)
            SchoolTeacherLessonAnnotation.query.filter_by(
                structure_id=sid, lesson_file_id=item.id
            ).delete(synchronize_session=False)
            db.session.delete(item)
    # The outbox and DB deletion commit atomically; R2 deletion is retried.
    if db.session.query(SchoolLessonResource).filter_by(lesson_id=lesson.id).count():
        SchoolLessonResource.query.filter_by(lesson_id=lesson.id).delete(
            synchronize_session=False
        )
    had_private_files = bool(files)
    db.session.delete(lesson)
    db.session.commit()
    if had_private_files:
        # No persistent school cleanup worker is deployed. Process only this
        # lesson's queued objects now; failures remain retryable via Flask CLI.
        from ..services.school_file_deletions import process_school_file_deletions

        process_school_file_deletions(structure_id=sid, lesson_id=lesson_id)
    log_security_event(
        "school_lesson_deleted",
        actor_type="admin",
        meta={"structure_id": sid, "lesson_id": lesson_id},
    )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_admin_bp.post("/lessons/<int:lesson_id>/publish")
@admin_required
@admin_role_required("admin", "superadmin")
def school_lesson_publish(lesson_id):
    sid = _admin_structure_id()
    lesson = SchoolLesson.query.filter_by(id=lesson_id, structure_id=sid).first_or_404()
    SchoolClass.query.filter_by(id=lesson.class_id, structure_id=sid).first_or_404()
    if lesson.published_at is None:
        lesson.published_at = utc_now()
        db.session.commit()
        log_security_event(
            "school_lesson_published", actor_type="admin", meta={"structure_id": sid}
        )
    return redirect(url_for("parent_communications.school_lessons_index"), code=303)


@parent_bp.get("/lessons/files/<int:file_id>")
@_parent_required
def parent_download_lesson_file(contact, file_id):
    """Only members of this lesson's class may receive a short-lived private URL."""
    from ..models.school_private_file import SchoolPrivateLessonFile
    from ..services.school_object_storage import (
        SchoolStorageUnavailable,
        signed_download_url,
    )

    item = SchoolPrivateLessonFile.query.filter_by(
        id=file_id, structure_id=contact.structure_id
    ).first_or_404()
    lesson = (
        SchoolLesson.query.join(
            SchoolClassParentMembership,
            SchoolClassParentMembership.class_id == SchoolLesson.class_id,
        )
        .join(SchoolClass, SchoolClass.id == SchoolLesson.class_id)
        .filter(
            SchoolLesson.id == item.lesson_id,
            SchoolLesson.structure_id == contact.structure_id,
            SchoolClass.structure_id == contact.structure_id,
            SchoolClassParentMembership.structure_id == contact.structure_id,
            SchoolClassParentMembership.parent_contact_id == contact.id,
            SchoolLesson.published_at.isnot(None),
        )
        .first_or_404()
    )
    inline = request.args.get("view") == "gallery"
    if inline and (
        item.content_type not in {"image/png", "image/jpeg"}
        or not item.label.startswith("[gallery] ")
    ):
        abort(404)
    try:
        response = redirect(
            signed_download_url(
                structure_id=contact.structure_id,
                lesson_id=lesson.id,
                key=item.object_key,
                **({"inline": True} if inline else {}),
            ),
            code=303,
        )
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        log_security_event(
            "school_private_file_download_link_issued",
            actor_type="parent",
            actor_id=contact.id,
            meta={
                "structure_id": contact.structure_id,
                "lesson_id": lesson.id,
                "file_id": item.id,
            },
        )
        return response
    except SchoolStorageUnavailable:
        abort(503)


@parent_bp.get("/lessons/files/<int:file_id>/inline-pdf")
@_parent_required
def parent_inline_lesson_pdf(contact, file_id):
    """Authenticated same-origin PDF bytes; membership is checked on every request."""
    from flask import Response

    from ..models.school_private_file import SchoolPrivateLessonFile
    from ..services.school_object_storage import (
        SchoolStorageUnavailable,
        read_private_pdf,
    )

    item = SchoolPrivateLessonFile.query.filter_by(
        id=file_id, structure_id=contact.structure_id, content_type="application/pdf"
    ).first_or_404()
    lesson = (
        SchoolLesson.query.join(
            SchoolClassParentMembership,
            SchoolClassParentMembership.class_id == SchoolLesson.class_id,
        )
        .join(SchoolClass, SchoolClass.id == SchoolLesson.class_id)
        .filter(
            SchoolLesson.id == item.lesson_id,
            SchoolLesson.structure_id == contact.structure_id,
            SchoolClass.structure_id == contact.structure_id,
            SchoolClassParentMembership.structure_id == contact.structure_id,
            SchoolClassParentMembership.parent_contact_id == contact.id,
            SchoolLesson.published_at.isnot(None),
        )
        .first_or_404()
    )
    try:
        data = read_private_pdf(
            structure_id=contact.structure_id, lesson_id=lesson.id, key=item.object_key
        )
    except (SchoolStorageUnavailable, ValueError):
        abort(503)
    response = Response(data, mimetype="application/pdf")
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Content-Disposition"] = "inline"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@parent_bp.get("/lessons/files/<int:file_id>/read")
@_parent_required
def parent_read_lesson_pdf(contact, file_id):
    """Viewer shell only; PDF bytes still require membership on every fetch."""
    from ..models.school_private_file import SchoolPrivateLessonFile

    item = SchoolPrivateLessonFile.query.filter_by(
        id=file_id, structure_id=contact.structure_id, content_type="application/pdf"
    ).first_or_404()
    authorized = (
        SchoolLesson.query.join(
            SchoolClassParentMembership,
            SchoolClassParentMembership.class_id == SchoolLesson.class_id,
        )
        .join(SchoolClass, SchoolClass.id == SchoolLesson.class_id)
        .filter(
            SchoolLesson.id == item.lesson_id,
            SchoolLesson.structure_id == contact.structure_id,
            SchoolClass.structure_id == contact.structure_id,
            SchoolClassParentMembership.structure_id == contact.structure_id,
            SchoolClassParentMembership.parent_contact_id == contact.id,
            SchoolLesson.published_at.isnot(None),
        )
        .first_or_404()
    )
    return render_template(
        "school_interactive_lesson_prototype.html",
        pdf_url=url_for("parent_portal.parent_inline_lesson_pdf", file_id=item.id),
        annotations_url=url_for(
            "parent_portal.parent_lesson_annotations", file_id=item.id
        ),
    )


@parent_bp.route("/lessons/files/<int:file_id>/annotations", methods=["GET", "PUT"])
@_parent_required
@limiter.limit("30 per minute")
def parent_lesson_annotations(contact, file_id):
    """Private parent-scoped draft; CSRFProtect applies to PUT."""
    import json

    from flask import jsonify

    from ..models.school_lesson_annotation import SchoolLessonAnnotation
    from ..models.school_private_file import SchoolPrivateLessonFile

    item = SchoolPrivateLessonFile.query.filter_by(
        id=file_id, structure_id=contact.structure_id, content_type="application/pdf"
    ).first_or_404()
    (
        SchoolLesson.query.join(
            SchoolClassParentMembership,
            SchoolClassParentMembership.class_id == SchoolLesson.class_id,
        )
        .join(SchoolClass, SchoolClass.id == SchoolLesson.class_id)
        .filter(
            SchoolLesson.id == item.lesson_id,
            SchoolLesson.structure_id == contact.structure_id,
            SchoolClass.structure_id == contact.structure_id,
            SchoolClassParentMembership.structure_id == contact.structure_id,
            SchoolClassParentMembership.parent_contact_id == contact.id,
            SchoolLesson.published_at.isnot(None),
        )
        .first_or_404()
    )
    annotation = SchoolLessonAnnotation.query.filter_by(
        structure_id=contact.structure_id,
        lesson_file_id=item.id,
        parent_contact_id=contact.id,
    ).first()
    if request.method == "GET":
        response = jsonify(
            json.loads(annotation.strokes_json)
            if annotation
            else {"version": 1, "strokes": {}}
        )
        response.headers["Cache-Control"] = "private, no-store"
        return response

    data = _validate_lesson_annotation_payload(request)
    if annotation is None:
        annotation = SchoolLessonAnnotation(
            structure_id=contact.structure_id,
            lesson_file_id=item.id,
            parent_contact_id=contact.id,
        )
        db.session.add(annotation)
    annotation.strokes_json = json.dumps(data, separators=(",", ":"))
    annotation.updated_at = datetime.now(UTC)
    db.session.commit()
    response = jsonify({"saved": True})
    response.headers["Cache-Control"] = "private, no-store"
    return response


def _validate_lesson_annotation_payload(incoming_request):
    """Bounded shared validator for parent and teacher annotations."""
    if (
        incoming_request.content_length is None
        or incoming_request.content_length > 200_000
    ):
        abort(413)
    data = incoming_request.get_json(silent=True)
    if (
        not isinstance(data, dict)
        or set(data) != {"version", "strokes"}
        or data["version"] != 1
    ):
        abort(400)
    strokes = data["strokes"]
    if not isinstance(strokes, dict) or len(strokes) > 100:
        abort(400)
    count = 0
    for page, items in strokes.items():
        if (
            not str(page).isdigit()
            or int(page) < 1
            or int(page) > 1000
            or not isinstance(items, list)
        ):
            abort(400)
        count += len(items)
        if count > 1000:
            abort(400)
        for stroke in items:
            if not isinstance(stroke, dict) or set(stroke) != {
                "tool",
                "color",
                "points",
                "page",
            }:
                abort(400)
            if stroke["tool"] not in ("pen", "marker", "eraser") or not isinstance(
                stroke["color"], str
            ):
                abort(400)
            if not __import__("re").fullmatch(r"#[0-9a-fA-F]{6}", stroke["color"]):
                abort(400)
            if type(stroke["page"]) is not int or stroke["page"] != int(page):
                abort(400)
            points = stroke["points"]
            if not isinstance(points, list) or len(points) > 2000:
                abort(400)
            for pt in points:
                if (
                    not isinstance(pt, list)
                    or len(pt) != 2
                    or any(
                        type(v) not in (int, float)
                        or not __import__("math").isfinite(v)
                        or not 0 <= v <= 1
                        for v in pt
                    )
                ):
                    abort(400)
    return data


@parent_bp.get("/gallery")
@_parent_required
def parent_gallery(contact):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import parent_can_view

    albums = (
        SchoolGalleryAlbum.query.filter_by(structure_id=contact.structure_id)
        .filter(SchoolGalleryAlbum.published_at.isnot(None))
        .order_by(SchoolGalleryAlbum.id.desc())
        .all()
    )
    albums = [album for album in albums if parent_can_view(album, contact)]
    photos = (
        SchoolGalleryPhoto.query.filter(
            SchoolGalleryPhoto.structure_id == contact.structure_id,
            SchoolGalleryPhoto.album_id.in_([album.id for album in albums]),
            SchoolGalleryPhoto.deletion_requested_at.is_(None),
            SchoolGalleryPhoto.upload_pending.is_(False),
        )
        .order_by(SchoolGalleryPhoto.id)
        .all()
        if albums
        else []
    )
    grouped = {}
    for photo in photos:
        grouped.setdefault(photo.album_id, []).append(photo)
    return render_template(
        "school_gallery_parent.html",
        albums=albums,
        photos=grouped,
        bg=_parent_locale(contact.preferred_locale) == "bg",
    )


@parent_bp.get("/gallery/photos/<int:photo_id>")
@_parent_required
def parent_gallery_album_photo(contact, photo_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import parent_can_view
    from ..services.school_gallery_storage import photo_url

    photo = SchoolGalleryPhoto.query.filter_by(
        id=photo_id,
        structure_id=contact.structure_id,
        deletion_requested_at=None,
        upload_pending=False,
    ).first_or_404()
    album = SchoolGalleryAlbum.query.filter_by(
        id=photo.album_id, structure_id=contact.structure_id
    ).first_or_404()
    if not parent_can_view(album, contact):
        abort(404)
    try:
        response = redirect(
            photo_url(contact.structure_id, album.id, photo.object_key), code=303
        )
    except Exception:
        return abort(503)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@parent_admin_bp.get("/gallery")
@admin_required
@admin_role_required("admin", "superadmin")
def admin_gallery():
    from ..models.school_gallery import SchoolGalleryAlbum
    from ..services.school_gallery_access import admin_can_manage

    sid = _admin_structure_id()
    classes = (
        SchoolClass.query.filter_by(structure_id=sid).order_by(SchoolClass.name).all()
    )

    albums = (
        SchoolGalleryAlbum.query.filter_by(structure_id=sid)
        .order_by(SchoolGalleryAlbum.id.desc())
        .all()
    )

    from ..models.school_gallery import SchoolGalleryPhoto

    albums = [a for a in albums if admin_can_manage(a, sid)]
    photos = {}
    for photo in (
        SchoolGalleryPhoto.query.filter(
            SchoolGalleryPhoto.structure_id == sid,
            SchoolGalleryPhoto.album_id.in_([a.id for a in albums]),
        )
        .order_by(SchoolGalleryPhoto.id)
        .all()
    ):
        photos.setdefault(photo.album_id, []).append(photo)
    return render_template(
        "school_gallery_admin.html",
        classes=classes,
        albums=albums,
        photos=photos,
        bg=_parent_locale() == "bg",
    )


@parent_admin_bp.post("/gallery/albums")
@admin_required
@admin_role_required("admin", "superadmin")
def admin_gallery_create():
    from ..models.school_gallery import SchoolGalleryAlbum

    sid = _admin_structure_id()
    title = (request.form.get("title") or "").strip()
    raw_class = request.form.get("class_id", "")

    if not title or len(title) > 200:
        abort(400)

    class_id = None

    if raw_class != "all":
        class_id = request.form.get("class_id", type=int)
        if not class_id:
            abort(400)

        SchoolClass.query.filter_by(
            id=class_id,
            structure_id=sid,
        ).first_or_404()

    album = SchoolGalleryAlbum(
        structure_id=sid,
        class_id=class_id,
        created_by_admin_id=current_user.id,
        title=title,
    )

    db.session.add(album)
    db.session.commit()

    return redirect(
        url_for("parent_communications.admin_gallery"),
        code=303,
    )


@parent_admin_bp.post("/gallery/albums/<int:album_id>/photos")
@admin_required
@admin_role_required("admin", "superadmin")
@limiter.limit("20 per hour")
def admin_gallery_upload(album_id):
    sid = _admin_structure_id()
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import admin_can_manage
    from ..services.school_object_storage import MAX_FILE_BYTES

    album = (
        SchoolGalleryAlbum.query.filter_by(
            id=album_id,
            structure_id=sid,
        )
        .with_for_update()
        .first_or_404()
    )

    if not admin_can_manage(album, sid):
        abort(404)

    if album.published_at is not None:
        abort(409)

    if request.form.get("permission_confirmed") != "yes":
        abort(400)

    image = request.files.get("photo")
    label = (request.form.get("label") or "").strip()

    if image is None or not label or len(label) > 200:
        abort(400)

    if (
        SchoolGalleryPhoto.query.filter_by(
            structure_id=sid,
            album_id=album.id,
        ).count()
        >= 30
    ):
        abort(409)

    data = image.stream.read(MAX_FILE_BYTES + 1)

    from ..services.school_gallery_upload import save_gallery_photo

    try:
        save_gallery_photo(sid, album.id, label, data)
    except ValueError:
        db.session.rollback()
        abort(400)
    except Exception:
        db.session.rollback()
        abort(503)

    return redirect(
        url_for(
            "parent_communications.admin_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )


@parent_admin_bp.post("/gallery/albums/<int:album_id>/publish")
@admin_required
@admin_role_required("admin", "superadmin")
@limiter.limit("20 per hour")
def admin_gallery_publish(album_id):
    sid = _admin_structure_id()
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import admin_can_manage

    album = (
        SchoolGalleryAlbum.query.filter_by(
            id=album_id,
            structure_id=sid,
        )
        .with_for_update()
        .first_or_404()
    )

    if not admin_can_manage(album, sid):
        abort(404)

    if not SchoolGalleryPhoto.query.filter_by(
        structure_id=sid,
        album_id=album.id,
        deletion_requested_at=None,
        upload_pending=False,
    ).first():
        abort(400)

    if album.published_at is None:
        album.published_at = datetime.now(UTC)
        db.session.commit()

    return redirect(
        url_for(
            "parent_communications.admin_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )


@parent_admin_bp.post("/gallery/photos/<int:photo_id>/delete")
@admin_required
@admin_role_required("admin", "superadmin")
@limiter.limit("30 per hour")
def admin_gallery_delete(photo_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import admin_can_manage
    from ..services.school_gallery_deletion import remove_photo

    sid = _admin_structure_id()
    photo = SchoolGalleryPhoto.query.filter_by(
        id=photo_id, structure_id=sid
    ).first_or_404()
    album = (
        SchoolGalleryAlbum.query.filter_by(id=photo.album_id, structure_id=sid)
        .with_for_update()
        .first_or_404()
    )
    if not admin_can_manage(album, sid):
        abort(404)
    try:
        remove_photo(photo)
    except Exception:
        db.session.rollback()
        abort(503)
    return redirect(
        url_for(
            "parent_communications.admin_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )


@parent_admin_bp.get("/gallery/photos/<int:photo_id>")
@admin_required
@admin_role_required("admin", "superadmin")
def admin_gallery_preview(photo_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import admin_can_manage
    from ..services.school_gallery_storage import photo_url

    sid = _admin_structure_id()
    photo = SchoolGalleryPhoto.query.filter_by(
        id=photo_id, structure_id=sid, deletion_requested_at=None, upload_pending=False
    ).first_or_404()
    album = SchoolGalleryAlbum.query.filter_by(
        id=photo.album_id, structure_id=sid
    ).first_or_404()
    if not admin_can_manage(album, sid):
        abort(404)
    try:
        response = redirect(photo_url(sid, album.id, photo.object_key), code=303)
    except Exception:
        return abort(503)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@parent_admin_bp.post("/gallery/albums/<int:album_id>/delete")
@admin_required
@admin_role_required("admin", "superadmin")
@limiter.limit("10 per hour")
def admin_gallery_delete_album(album_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import admin_can_manage

    sid = _admin_structure_id()
    album = (
        SchoolGalleryAlbum.query.filter_by(id=album_id, structure_id=sid)
        .with_for_update()
        .first_or_404()
    )
    if not admin_can_manage(album, sid):
        abort(404)
    if SchoolGalleryPhoto.query.filter_by(structure_id=sid, album_id=album.id).first():
        abort(409)
    db.session.delete(album)
    db.session.commit()
    return redirect(
        url_for(
            "parent_communications.admin_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )

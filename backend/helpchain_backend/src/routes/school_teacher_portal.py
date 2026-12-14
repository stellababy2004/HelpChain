"""School-scoped teacher portal; invitation delivery remains disabled."""

import calendar
import re
from datetime import UTC, date, datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from flask import (
    Blueprint,
    abort,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import and_, or_

from backend.extensions import db, limiter
from backend.helpchain_backend.src.models.parent_communication import (
    SchoolEvent,
    SchoolEventClass,
)
from backend.helpchain_backend.src.models.school_lessons import (
    SchoolClass,
    SchoolLesson,
    SchoolLessonResource,
)
from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.models.school_teacher import (
    SchoolTeacher,
    SchoolTeacherAccessToken,
    SchoolTeacherClassGrant,
)
from backend.helpchain_backend.src.models.school_teacher_event import (
    SchoolTeacherClassEvent,
)
from backend.helpchain_backend.src.security_logging import log_security_event
from backend.helpchain_backend.src.services.school_object_storage import (
    MAX_FILE_BYTES,
    SchoolStorageUnavailable,
    delete_private,
    signed_download_url,
    upload_private,
)
from backend.helpchain_backend.src.services.school_teacher_access import (
    teacher_can_access_class,
)
from backend.helpchain_backend.src.services.school_teacher_auth import (
    as_utc,
    consume_teacher_token,
    issue_teacher_token,
    utc_now,
)

teacher_bp = Blueprint("school_teacher_portal", __name__, url_prefix="/teachers")


def teacher_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        tid, sid = session.get("school_teacher_id"), session.get(
            "school_teacher_structure_id"
        )
        if type(tid) is not int or type(sid) is not int:
            return redirect(url_for("school_teacher_portal.teacher_start"), code=303)
        teacher = SchoolTeacher.query.filter_by(
            id=tid, structure_id=sid, is_active=True
        ).first()
        if teacher is None:
            session.pop("school_teacher_id", None)
            session.pop("school_teacher_structure_id", None)
            abort(403)
        return view(teacher, *args, **kwargs)

    return wrapped


@teacher_bp.get("/welcome")
def school_welcome():
    return render_template("school_welcome.html")


@teacher_bp.get("/")
def teacher_start():
    return render_template("school_teacher_portal.html", page="start")


@teacher_bp.post("/request-link")
@limiter.limit("3 per hour")
def teacher_request_link():
    """Request a one-time link for an existing, allowlisted school teacher."""
    email = str(request.form.get("email") or "").strip().lower()
    allowed = {
        item.strip().lower()
        for item in str(
            current_app.config.get("SCHOOL_TEACHER_EMAIL_ALLOWLIST") or ""
        ).split(",")
        if item.strip()
    }
    enabled = current_app.config.get("SCHOOL_TEACHER_INVITATIONS_ENABLED", False)
    if (
        enabled
        and email in allowed
        and len(email) <= 254
        and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email)
    ):
        matches = (
            SchoolTeacher.query.filter_by(email=email, is_active=True).limit(2).all()
        )
        teacher = matches[0] if len(matches) == 1 else None
        if (
            teacher
            and SchoolTeacherClassGrant.query.filter_by(
                teacher_id=teacher.id, structure_id=teacher.structure_id
            ).first()
        ):
            last = (
                SchoolTeacherAccessToken.query.filter_by(
                    structure_id=teacher.structure_id, teacher_id=teacher.id
                )
                .order_by(SchoolTeacherAccessToken.id.desc())
                .first()
            )
            if not last or as_utc(last.created_at) <= utc_now() - timedelta(minutes=15):
                raw = issue_teacher_token(
                    structure_id=teacher.structure_id, teacher_id=teacher.id
                )
                if raw:
                    from backend.mail_service import send_notification_email

                    sent = send_notification_email(
                        teacher.email,
                        "HelpChain École — Accès enseignant / Учителски достъп",
                        "emails/school_teacher_magic_link.html",
                        {
                            "teacher_name": teacher.display_name,
                            "teacher_link": url_for(
                                "school_teacher_portal.teacher_consume",
                                token=raw,
                                _external=True,
                            ),
                        },
                        purpose="school_teacher_access",
                        structure_id=teacher.structure_id,
                        require_actual_delivery=True,
                        structured_result=True,
                    )
                    if sent == "not_accepted":
                        SchoolTeacherAccessToken.query.filter_by(
                            structure_id=teacher.structure_id,
                            teacher_id=teacher.id,
                            used_at=None,
                        ).update({"used_at": utc_now()}, synchronize_session=False)
                        db.session.commit()
    return render_template("school_teacher_portal.html", page="request_result"), 200


@teacher_bp.get("/access/<token>")
def teacher_consume(token):
    teacher = consume_teacher_token(token)
    if teacher is None:
        abort(403)
    session.clear()
    session["school_teacher_id"] = teacher.id
    session["school_teacher_structure_id"] = teacher.structure_id
    session.permanent = False
    return redirect(url_for("school_teacher_portal.teacher_home"), code=303)


@teacher_bp.get("/home")
@teacher_required
def teacher_home(teacher):
    grants = SchoolTeacherClassGrant.query.filter_by(
        structure_id=teacher.structure_id, teacher_id=teacher.id
    ).all()
    ids = [
        grant.class_id
        for grant in grants
        if teacher_can_access_class(
            structure_id=teacher.structure_id,
            teacher_id=teacher.id,
            class_id=grant.class_id,
        )
    ]
    classes = (
        SchoolClass.query.filter(
            SchoolClass.structure_id == teacher.structure_id, SchoolClass.id.in_(ids)
        )
        .order_by(SchoolClass.name)
        .all()
        if ids
        else []
    )
    return render_template(
        "school_teacher_portal.html", page="home", teacher=teacher, classes=classes
    )


@teacher_bp.get("/calendar")
@teacher_required
def teacher_calendar(teacher):
    """Monthly read-only calendar scoped to the teacher's granted classes."""
    month_value = request.args.get("month", "")
    today = date.today()
    try:
        if not month_value:
            year, month = today.year, today.month
        else:
            selected = datetime.strptime(month_value, "%Y-%m")
            if selected.strftime("%Y-%m") != month_value:
                abort(400)
            year, month = selected.year, selected.month
        if not 2000 <= year <= 2100:
            abort(400)
    except ValueError:
        abort(400)
    grants = SchoolTeacherClassGrant.query.filter_by(
        structure_id=teacher.structure_id, teacher_id=teacher.id
    ).all()
    ids = [
        grant.class_id
        for grant in grants
        if teacher_can_access_class(
            structure_id=teacher.structure_id,
            teacher_id=teacher.id,
            class_id=grant.class_id,
        )
    ]
    classes = (
        SchoolClass.query.filter(
            SchoolClass.structure_id == teacher.structure_id, SchoolClass.id.in_(ids)
        ).all()
        if ids
        else []
    )
    first = date(year, month, 1)
    last = date(year, month, calendar.monthrange(year, month)[1])
    lessons = (
        SchoolLesson.query.filter(
            SchoolLesson.structure_id == teacher.structure_id,
            SchoolLesson.class_id.in_(ids),
            SchoolLesson.lesson_date >= first,
            SchoolLesson.lesson_date <= last,
        )
        .order_by(SchoolLesson.lesson_date, SchoolLesson.id)
        .all()
        if ids
        else []
    )
    lessons_by_day = {}
    for lesson in lessons:
        if (
            lesson.published_at is not None
            or lesson.created_by_teacher_id == teacher.id
        ):
            lessons_by_day.setdefault(lesson.lesson_date.day, []).append(lesson)
    paris = ZoneInfo("Europe/Paris")
    month_start_utc = datetime(year, month, 1, tzinfo=paris).astimezone(UTC)
    next_year = year + (month == 12)
    next_month = 1 if month == 12 else month + 1
    month_end_utc = datetime(next_year, next_month, 1, tzinfo=paris).astimezone(UTC)
    event_rows = (
        SchoolTeacherClassEvent.query.filter(
            SchoolTeacherClassEvent.structure_id == teacher.structure_id,
            SchoolTeacherClassEvent.class_id.in_(ids),
            SchoolTeacherClassEvent.starts_at >= month_start_utc,
            SchoolTeacherClassEvent.starts_at < month_end_utc,
        )
        .order_by(SchoolTeacherClassEvent.starts_at)
        .all()
        if ids
        else []
    )
    events_by_day = {}
    for event in event_rows:
        local_start = event.starts_at.replace(tzinfo=UTC).astimezone(paris)
        events_by_day.setdefault(local_start.day, []).append((event, local_start))
    # Explicit admin audiences only; legacy recipient-only events remain private.
    scoped_class_events = db.session.query(SchoolEventClass.event_id).filter(
        SchoolEventClass.structure_id == teacher.structure_id,
        SchoolEventClass.class_id.in_(ids),
    )
    admin_events = (
        SchoolEvent.query.filter(
            SchoolEvent.structure_id == teacher.structure_id,
            SchoolEvent.starts_at >= month_start_utc,
            SchoolEvent.starts_at < month_end_utc,
            or_(
                SchoolEvent.audience_scope == "school",
                and_(
                    SchoolEvent.audience_scope == "classes",
                    SchoolEvent.id.in_(scoped_class_events),
                ),
            ),
        )
        .order_by(SchoolEvent.starts_at)
        .all()
    )
    admin_events_by_day = {}
    for event in admin_events:
        local_start = event.starts_at.replace(tzinfo=UTC).astimezone(paris)
        admin_events_by_day.setdefault(local_start.day, []).append((event, local_start))
    weeks = calendar.Calendar(firstweekday=0).monthdatescalendar(year, month)
    previous = first - timedelta(days=1)
    following = last + timedelta(days=1)
    return render_template(
        "school_teacher_portal.html",
        page="calendar",
        teacher=teacher,
        weeks=weeks,
        year=year,
        month=month,
        lessons_by_day=lessons_by_day,
        events_by_day=events_by_day,
        admin_events_by_day=admin_events_by_day,
        classes=classes,
        classes_by_id={item.id: item for item in classes},
        previous_month=previous.strftime("%Y-%m"),
        next_month=following.strftime("%Y-%m"),
    )


@teacher_bp.post("/classes/<int:class_id>/events/create")
@teacher_required
def teacher_create_class_event(teacher, class_id):
    """Create a teacher-only calendar event for an explicitly granted class."""
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    title = (request.form.get("title") or "").strip()
    kind = (request.form.get("kind") or "").strip()
    if not title or len(title) > 200 or any(ord(char) < 32 for char in title):
        abort(400)
    if kind not in {"exam", "holiday", "meeting", "other"}:
        abort(400)
    try:
        starts_at = datetime.fromisoformat(request.form.get("starts_at") or "")
        if starts_at.tzinfo is None and request.form.get("local_datetime") == "1":
            paris = ZoneInfo("Europe/Paris")
            first = starts_at.replace(tzinfo=paris, fold=0)
            second = starts_at.replace(tzinfo=paris, fold=1)
            if first.utcoffset() != second.utcoffset():
                abort(400)  # Ambiguous or nonexistent local time at DST transition.
            starts_at = first
        if starts_at.tzinfo is None:
            abort(400)
        starts_at = starts_at.astimezone(UTC)
    except ValueError:
        abort(400)
    db.session.add(
        SchoolTeacherClassEvent(
            structure_id=teacher.structure_id,
            class_id=class_id,
            created_by_teacher_id=teacher.id,
            title=title,
            kind=kind,
            starts_at=starts_at,
        )
    )
    db.session.commit()
    return redirect(
        url_for(
            "school_teacher_portal.teacher_calendar", month=starts_at.strftime("%Y-%m")
        ),
        code=303,
    )


@teacher_bp.post("/classes/<int:class_id>/rename")
@teacher_required
def teacher_rename_class(teacher, class_id):
    """Rename only a class explicitly granted to this active teacher."""
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    school_class = SchoolClass.query.filter_by(
        id=class_id, structure_id=teacher.structure_id
    ).first_or_404()
    name = (request.form.get("name") or "").strip()
    if not name or len(name) > 120 or any(ord(char) < 32 for char in name):
        abort(400)
    duplicate = SchoolClass.query.filter_by(
        structure_id=teacher.structure_id, name=name
    ).first()
    if duplicate is not None and duplicate.id != school_class.id:
        abort(409)
    school_class.name = name
    db.session.commit()
    log_security_event(
        "school_teacher_class_renamed",
        actor_type="teacher",
        meta={"structure_id": teacher.structure_id, "class_id": class_id},
    )
    return redirect(
        url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303
    )


@teacher_bp.get("/classes/<int:class_id>")
@teacher_required
def teacher_class(teacher, class_id):
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    school_class = SchoolClass.query.filter_by(
        id=class_id, structure_id=teacher.structure_id
    ).first_or_404()
    lessons = (
        SchoolLesson.query.filter_by(
            class_id=class_id, structure_id=teacher.structure_id
        )
        .order_by(SchoolLesson.lesson_date.desc())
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
    file_rows = (
        SchoolPrivateLessonFile.query.filter(
            SchoolPrivateLessonFile.structure_id == teacher.structure_id,
            SchoolPrivateLessonFile.lesson_id.in_([item.id for item in lessons]),
        ).all()
        if lessons
        else []
    )
    files_by_lesson = {}
    for item in file_rows:
        files_by_lesson.setdefault(item.lesson_id, []).append(item)
    return render_template(
        "school_teacher_portal.html",
        page="class",
        school_class=school_class,
        lessons=lessons,
        teacher=teacher,
        resources_by_lesson=resources_by_lesson,
        files_by_lesson=files_by_lesson,
    )


@teacher_bp.get("/classes/<int:class_id>/parent-preview")
@teacher_required
def teacher_parent_preview(teacher, class_id):
    """Render the parent lesson template without impersonating a parent."""
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    school_class = SchoolClass.query.filter_by(
        id=class_id, structure_id=teacher.structure_id
    ).first_or_404()
    lessons = (
        SchoolLesson.query.filter_by(
            class_id=class_id, structure_id=teacher.structure_id
        )
        .filter(SchoolLesson.published_at.isnot(None))
        .order_by(SchoolLesson.lesson_date.desc(), SchoolLesson.id.desc())
        .limit(100)
        .all()
    )
    lesson_ids = [lesson.id for lesson in lessons]
    resources_by_lesson = {}
    files_by_lesson = {}
    if lesson_ids:
        for resource in SchoolLessonResource.query.filter(
            SchoolLessonResource.lesson_id.in_(lesson_ids)
        ).all():
            resources_by_lesson.setdefault(resource.lesson_id, []).append(resource)
        for file in SchoolPrivateLessonFile.query.filter(
            SchoolPrivateLessonFile.structure_id == teacher.structure_id,
            SchoolPrivateLessonFile.lesson_id.in_(lesson_ids),
        ).all():
            files_by_lesson.setdefault(file.lesson_id, []).append(file)
    response = render_template(
        "school_lessons_parent.html",
        lessons=lessons,
        resources_by_lesson=resources_by_lesson,
        files_by_lesson=files_by_lesson,
        bg=request.args.get("lang") != "fr",
        teacher_preview=True,
        preview_class=school_class,
    )
    from flask import make_response

    result = make_response(response)
    result.headers["Cache-Control"] = "private, no-store"
    result.headers["X-Robots-Tag"] = "noindex, nofollow"
    return result


@teacher_bp.post("/classes/<int:class_id>/lessons/<int:lesson_id>/resources/create")
@teacher_required
def teacher_add_resource(teacher, class_id, lesson_id):
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    lesson = SchoolLesson.query.filter_by(
        id=lesson_id,
        structure_id=teacher.structure_id,
        class_id=class_id,
        created_by_teacher_id=teacher.id,
    ).first_or_404()
    label = (request.form.get("label") or "").strip()
    url = (request.form.get("resource_url") or "").strip()
    parsed = urlsplit(url)
    if (
        not label
        or len(label) > 200
        or len(url) > 2048
        or parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or any(ord(c) < 32 for c in url)
    ):
        abort(400)
    if SchoolLessonResource.query.filter_by(lesson_id=lesson.id).count() >= 10:
        abort(400)
    db.session.add(
        SchoolLessonResource(lesson_id=lesson.id, label=label, resource_url=url)
    )
    db.session.commit()
    return redirect(
        url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303
    )


@teacher_bp.post("/classes/<int:class_id>/lessons/<int:lesson_id>/publish")
@teacher_required
def teacher_publish_lesson(teacher, class_id, lesson_id):
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    lesson = SchoolLesson.query.filter_by(
        id=lesson_id,
        structure_id=teacher.structure_id,
        class_id=class_id,
        created_by_teacher_id=teacher.id,
    ).first_or_404()
    if lesson.published_at is None:
        lesson.published_at = datetime.now(UTC)
        db.session.commit()
    return redirect(
        url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303
    )


@teacher_bp.post("/logout")
@teacher_required
def teacher_logout(teacher):
    session.pop("school_teacher_id", None)
    session.pop("school_teacher_structure_id", None)
    return redirect(url_for("school_teacher_portal.teacher_start"), code=303)


@teacher_bp.post("/classes/<int:class_id>/lessons/create")
@teacher_required
def teacher_create_lesson(teacher, class_id):
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    title = (request.form.get("title") or "").strip()
    subject = (request.form.get("subject") or "").strip()
    if not title or not subject or len(title) > 200 or len(subject) > 120:
        abort(400)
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
    db.session.add(
        SchoolLesson(
            structure_id=teacher.structure_id,
            class_id=class_id,
            created_by_teacher_id=teacher.id,
            created_by_admin_id=None,
            subject=subject,
            title=title,
            summary=summary or None,
            homework=homework or None,
            lesson_date=lesson_date,
            published_at=None,
        )
    )
    db.session.commit()
    return redirect(
        url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303
    )


@teacher_bp.post("/classes/<int:class_id>/lessons/<int:lesson_id>/edit")
@teacher_required
def teacher_edit_lesson(teacher, class_id, lesson_id):
    """Edit only an unpublished lesson authored by this teacher in an allowed class."""
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    lesson = SchoolLesson.query.filter_by(
        id=lesson_id,
        class_id=class_id,
        structure_id=teacher.structure_id,
        created_by_teacher_id=teacher.id,
        published_at=None,
    ).first_or_404()
    title = (request.form.get("title") or "").strip()
    subject = (request.form.get("subject") or "").strip()
    summary = (request.form.get("summary") or "").strip()
    homework = (request.form.get("homework") or "").strip()
    if not title or len(title) > 200 or not subject or len(subject) > 120:
        abort(400)
    if len(summary) > 10000 or len(homework) > 10000:
        abort(400)
    try:
        lesson_date = datetime.strptime(
            request.form.get("lesson_date", ""), "%Y-%m-%d"
        ).date()
    except ValueError:
        abort(400)
    lesson.title = title
    lesson.subject = subject
    lesson.summary = summary or None
    lesson.homework = homework or None
    lesson.lesson_date = lesson_date
    db.session.commit()
    return redirect(
        url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303
    )


@teacher_bp.post("/classes/<int:class_id>/lessons/<int:lesson_id>/files")
@teacher_required
@limiter.limit("20 per hour", methods=["POST"])
def teacher_upload_lesson_file(teacher, class_id, lesson_id):
    """Upload only to this teacher's own lesson in an explicitly granted class."""
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    lesson = SchoolLesson.query.filter_by(
        id=lesson_id,
        class_id=class_id,
        structure_id=teacher.structure_id,
        created_by_teacher_id=teacher.id,
    ).first_or_404()
    label = (request.form.get("label") or "").strip()
    if not label or len(label) > 200:
        abort(400)
    if (
        SchoolPrivateLessonFile.query.filter_by(
            lesson_id=lesson.id, structure_id=teacher.structure_id
        ).count()
        >= 10
    ):
        abort(400)
    uploaded = request.files.get("file")
    if uploaded is None:
        abort(400)
    filename = uploaded.filename or ""
    if (
        not filename
        or len(filename) > 255
        or "/" in filename
        or "\\" in filename
        or any(ord(char) < 32 for char in filename)
    ):
        abort(400)
    data = uploaded.stream.read(MAX_FILE_BYTES + 1)
    if not data or len(data) > MAX_FILE_BYTES:
        abort(413)
    gallery = request.form.get("gallery") == "1"
    if label.startswith("[gallery] "):
        abort(400)
    if gallery:
        from ..services.school_object_storage import detect_type

        if request.form.get("gallery_permission") != "1" or len(label) > 190:
            abort(400)
        try:
            if detect_type(data) not in {"image/png", "image/jpeg"}:
                abort(400)
        except ValueError:
            abort(400)
        label = "[gallery] " + label
    try:
        key, mime = upload_private(
            structure_id=teacher.structure_id, lesson_id=lesson.id, data=data
        )
    except ValueError:
        abort(400)
    except SchoolStorageUnavailable:
        current_app.logger.error("School private storage unavailable")
        abort(503)
    try:
        item = SchoolPrivateLessonFile(
            structure_id=teacher.structure_id,
            lesson_id=lesson.id,
            uploaded_by_teacher_id=teacher.id,
            label=label,
            object_key=key,
            content_type=mime,
            size_bytes=len(data),
        )
        db.session.add(item)
        db.session.commit()
    except Exception:
        db.session.rollback()
        try:
            delete_private(
                structure_id=teacher.structure_id, lesson_id=lesson.id, key=key
            )
        except Exception:
            current_app.logger.error("School private upload cleanup failed")
        current_app.logger.error("School private file metadata write failed")
        abort(503)
    log_security_event(
        "school_private_file_uploaded",
        actor_type="teacher",
        actor_id=teacher.id,
        meta={
            "structure_id": teacher.structure_id,
            "lesson_id": lesson.id,
            "file_id": item.id,
            "content_type": mime,
            "size_bytes": len(data),
        },
    )
    return redirect(
        url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303
    )


@teacher_bp.get("/classes/<int:class_id>/files/<int:file_id>")
@teacher_required
def teacher_download_lesson_file(teacher, class_id, file_id):
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    item = SchoolPrivateLessonFile.query.filter_by(
        id=file_id, structure_id=teacher.structure_id
    ).first_or_404()
    SchoolLesson.query.filter_by(
        id=item.lesson_id, class_id=class_id, structure_id=teacher.structure_id
    ).first_or_404()
    try:
        return redirect(
            signed_download_url(
                structure_id=teacher.structure_id,
                lesson_id=item.lesson_id,
                key=item.object_key,
            ),
            code=303,
        )
    except SchoolStorageUnavailable:
        abort(503)


def _authorized_teacher_pdf(teacher, class_id, file_id):
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    item = SchoolPrivateLessonFile.query.filter_by(
        id=file_id, structure_id=teacher.structure_id, content_type="application/pdf"
    ).first_or_404()
    SchoolLesson.query.filter_by(
        id=item.lesson_id, class_id=class_id, structure_id=teacher.structure_id
    ).first_or_404()
    return item


@teacher_bp.get("/classes/<int:class_id>/files/<int:file_id>/read")
@teacher_required
def teacher_read_lesson_pdf(teacher, class_id, file_id):
    item = _authorized_teacher_pdf(teacher, class_id, file_id)
    return render_template(
        "school_interactive_lesson_prototype.html",
        pdf_url=url_for(
            "school_teacher_portal.teacher_inline_lesson_pdf",
            class_id=class_id,
            file_id=item.id,
        ),
        annotations_url=url_for(
            "school_teacher_portal.teacher_lesson_annotations",
            class_id=class_id,
            file_id=item.id,
        ),
    )


@teacher_bp.get("/classes/<int:class_id>/files/<int:file_id>/inline-pdf")
@teacher_required
def teacher_inline_lesson_pdf(teacher, class_id, file_id):
    from flask import Response

    from backend.helpchain_backend.src.services.school_object_storage import (
        read_private_pdf,
    )

    item = _authorized_teacher_pdf(teacher, class_id, file_id)
    try:
        data = read_private_pdf(
            structure_id=teacher.structure_id,
            lesson_id=item.lesson_id,
            key=item.object_key,
        )
    except (SchoolStorageUnavailable, ValueError):
        abort(503)
    response = Response(data, mimetype="application/pdf")
    response.headers["Content-Disposition"] = "inline"
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@teacher_bp.route(
    "/classes/<int:class_id>/files/<int:file_id>/annotations", methods=["GET", "PUT"]
)
@teacher_required
@limiter.limit("30 per minute")
def teacher_lesson_annotations(teacher, class_id, file_id):
    import json
    from datetime import UTC, datetime

    from flask import jsonify

    from backend.helpchain_backend.src.models.school_lesson_annotation import (
        SchoolTeacherLessonAnnotation,
    )

    item = _authorized_teacher_pdf(teacher, class_id, file_id)
    annotation = SchoolTeacherLessonAnnotation.query.filter_by(
        structure_id=teacher.structure_id, lesson_file_id=item.id, teacher_id=teacher.id
    ).first()
    if request.method == "GET":
        response = jsonify(
            json.loads(annotation.strokes_json)
            if annotation
            else {"version": 1, "strokes": {}}
        )
        response.headers["Cache-Control"] = "private, no-store"
        return response

    from backend.helpchain_backend.src.routes.parent_portal import (
        _validate_lesson_annotation_payload,
    )

    data = _validate_lesson_annotation_payload(request)
    if annotation is None:
        annotation = SchoolTeacherLessonAnnotation(
            structure_id=teacher.structure_id,
            lesson_file_id=item.id,
            teacher_id=teacher.id,
        )
        db.session.add(annotation)
    annotation.strokes_json = json.dumps(data, separators=(",", ":"))
    annotation.updated_at = datetime.now(UTC)
    db.session.commit()
    response = jsonify({"saved": True})
    response.headers["Cache-Control"] = "private, no-store"
    return response


@teacher_bp.get("/gallery")
@teacher_required
def teacher_gallery(teacher):
    from ..models.school_gallery import SchoolGalleryAlbum
    from ..services.school_gallery_access import teacher_can_manage

    grants = SchoolTeacherClassGrant.query.filter_by(
        structure_id=teacher.structure_id,
        teacher_id=teacher.id,
    ).all()
    ids = [
        grant.class_id
        for grant in grants
        if teacher_can_access_class(
            structure_id=teacher.structure_id,
            teacher_id=teacher.id,
            class_id=grant.class_id,
        )
    ]
    classes = (
        SchoolClass.query.filter(
            SchoolClass.structure_id == teacher.structure_id,
            SchoolClass.id.in_(ids),
        )
        .order_by(SchoolClass.name)
        .all()
    )

    albums = (
        SchoolGalleryAlbum.query.filter_by(
            structure_id=teacher.structure_id,
            created_by_teacher_id=teacher.id,
        )
        .order_by(SchoolGalleryAlbum.id.desc())
        .all()
    )

    from ..models.school_gallery import SchoolGalleryPhoto

    albums = [a for a in albums if teacher_can_manage(a, teacher)]
    photos = {}
    for photo in (
        SchoolGalleryPhoto.query.filter(
            SchoolGalleryPhoto.structure_id == teacher.structure_id,
            SchoolGalleryPhoto.album_id.in_([a.id for a in albums]),
        )
        .order_by(SchoolGalleryPhoto.id)
        .all()
    ):
        photos.setdefault(photo.album_id, []).append(photo)
    return render_template(
        "school_gallery_teacher.html",
        classes=classes,
        albums=albums,
        photos=photos,
        bg=request.args.get("lang") != "fr",
    )


@teacher_bp.post("/gallery/albums")
@teacher_required
@limiter.limit("20 per hour")
def teacher_gallery_create(teacher):
    class_id = request.form.get("class_id", type=int)
    title = (request.form.get("title") or "").strip()

    if not title or len(title) > 200:
        abort(400)

    if not teacher_can_access_class(
        structure_id=teacher.structure_id,
        teacher_id=teacher.id,
        class_id=class_id,
    ):
        abort(404)

    from ..models.school_gallery import SchoolGalleryAlbum

    album = SchoolGalleryAlbum(
        structure_id=teacher.structure_id,
        class_id=class_id,
        created_by_teacher_id=teacher.id,
        title=title,
    )
    db.session.add(album)
    db.session.commit()

    return redirect(
        url_for(
            "school_teacher_portal.teacher_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )


@teacher_bp.post("/gallery/albums/<int:album_id>/photos")
@teacher_required
@limiter.limit("20 per hour")
def teacher_gallery_upload(teacher, album_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import teacher_can_manage

    album = (
        SchoolGalleryAlbum.query.filter_by(
            id=album_id,
            structure_id=teacher.structure_id,
        )
        .with_for_update()
        .first_or_404()
    )

    if not teacher_can_manage(album, teacher):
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
            structure_id=teacher.structure_id,
            album_id=album.id,
        ).count()
        >= 30
    ):
        abort(409)

    data = image.stream.read(MAX_FILE_BYTES + 1)

    from ..services.school_gallery_upload import save_gallery_photo

    try:
        save_gallery_photo(teacher.structure_id, album.id, label, data)
    except ValueError:
        db.session.rollback()
        abort(400)
    except Exception:
        db.session.rollback()
        abort(503)

    return redirect(
        url_for(
            "school_teacher_portal.teacher_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )


@teacher_bp.post("/gallery/albums/<int:album_id>/publish")
@teacher_required
@limiter.limit("20 per hour")
def teacher_gallery_publish(teacher, album_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import teacher_can_manage

    album = (
        SchoolGalleryAlbum.query.filter_by(
            id=album_id,
            structure_id=teacher.structure_id,
        )
        .with_for_update()
        .first_or_404()
    )

    if not teacher_can_manage(album, teacher):
        abort(404)

    if not SchoolGalleryPhoto.query.filter_by(
        structure_id=teacher.structure_id,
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
            "school_teacher_portal.teacher_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )


@teacher_bp.post("/gallery/photos/<int:photo_id>/delete")
@teacher_required
@limiter.limit("30 per hour")
def teacher_gallery_delete(teacher, photo_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import teacher_can_manage
    from ..services.school_gallery_deletion import remove_photo

    sid = teacher.structure_id
    photo = SchoolGalleryPhoto.query.filter_by(
        id=photo_id, structure_id=sid
    ).first_or_404()
    album = (
        SchoolGalleryAlbum.query.filter_by(id=photo.album_id, structure_id=sid)
        .with_for_update()
        .first_or_404()
    )
    if not teacher_can_manage(album, teacher):
        abort(404)
    try:
        remove_photo(photo)
    except Exception:
        db.session.rollback()
        abort(503)
    return redirect(
        url_for(
            "school_teacher_portal.teacher_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )


@teacher_bp.get("/gallery/photos/<int:photo_id>")
@teacher_required
def teacher_gallery_preview(teacher, photo_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import teacher_can_manage
    from ..services.school_gallery_storage import photo_url

    sid = teacher.structure_id
    photo = SchoolGalleryPhoto.query.filter_by(
        id=photo_id, structure_id=sid, deletion_requested_at=None, upload_pending=False
    ).first_or_404()
    album = SchoolGalleryAlbum.query.filter_by(
        id=photo.album_id, structure_id=sid
    ).first_or_404()
    if not teacher_can_manage(album, teacher):
        abort(404)
    try:
        target = photo_url(sid, album.id, photo.object_key)
    except Exception:
        abort(503)
    response = redirect(target, code=303)
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@teacher_bp.post("/gallery/albums/<int:album_id>/delete")
@teacher_required
@limiter.limit("10 per hour")
def teacher_gallery_delete_album(teacher, album_id):
    from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
    from ..services.school_gallery_access import teacher_can_manage

    sid = teacher.structure_id
    album = (
        SchoolGalleryAlbum.query.filter_by(id=album_id, structure_id=sid)
        .with_for_update()
        .first_or_404()
    )
    if not teacher_can_manage(album, teacher):
        abort(404)
    if SchoolGalleryPhoto.query.filter_by(structure_id=sid, album_id=album.id).first():
        abort(409)
    db.session.delete(album)
    db.session.commit()
    return redirect(
        url_for(
            "school_teacher_portal.teacher_gallery", lang=request.args.get("lang", "bg")
        ),
        code=303,
    )

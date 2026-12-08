"""School-scoped teacher portal; invitation delivery remains disabled."""

from datetime import UTC, datetime, timezone
from functools import wraps
from urllib.parse import urlsplit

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

from backend.extensions import db, limiter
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
    SchoolTeacherClassGrant,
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
    consume_teacher_token,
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
    except SchoolStorageUnavailable:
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

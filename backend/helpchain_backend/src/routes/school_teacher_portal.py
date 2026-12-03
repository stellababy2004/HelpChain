"""School-scoped teacher portal; invitation delivery remains disabled."""
from functools import wraps
from datetime import datetime, timezone

from flask import Blueprint, abort, redirect, render_template, request, session, url_for
from backend.extensions import db
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.services.school_teacher_auth import consume_teacher_token
from backend.helpchain_backend.src.services.school_teacher_access import teacher_can_access_class

teacher_bp = Blueprint("school_teacher_portal", __name__, url_prefix="/teachers")


def teacher_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        tid, sid = session.get("school_teacher_id"), session.get("school_teacher_structure_id")
        if type(tid) is not int or type(sid) is not int:
            return redirect(url_for("school_teacher_portal.teacher_start"), code=303)
        teacher = SchoolTeacher.query.filter_by(id=tid, structure_id=sid, is_active=True).first()
        if teacher is None:
            session.pop("school_teacher_id", None)
            session.pop("school_teacher_structure_id", None)
            abort(403)
        return view(teacher, *args, **kwargs)
    return wrapped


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
    ids = [grant.class_id for grant in grants if teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=grant.class_id)]
    classes = SchoolClass.query.filter(
        SchoolClass.structure_id == teacher.structure_id, SchoolClass.id.in_(ids)
    ).order_by(SchoolClass.name).all() if ids else []
    return render_template("school_teacher_portal.html", page="home", teacher=teacher, classes=classes)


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
    lessons = SchoolLesson.query.filter_by(
        class_id=class_id, structure_id=teacher.structure_id
    ).order_by(SchoolLesson.lesson_date.desc()).all()
    return render_template("school_teacher_portal.html", page="class", school_class=school_class, lessons=lessons, teacher=teacher)


@teacher_bp.post("/classes/<int:class_id>/lessons/<int:lesson_id>/publish")
@teacher_required
def teacher_publish_lesson(teacher, class_id, lesson_id):
    if not teacher_can_access_class(
        structure_id=teacher.structure_id, teacher_id=teacher.id, class_id=class_id
    ):
        abort(404)
    lesson = SchoolLesson.query.filter_by(
        id=lesson_id, structure_id=teacher.structure_id,
        class_id=class_id, created_by_teacher_id=teacher.id
    ).first_or_404()
    if lesson.published_at is None:
        lesson.published_at = datetime.now(timezone.utc)
        db.session.commit()
    return redirect(url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303)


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
        lesson_date = datetime.strptime(request.form.get("lesson_date", ""), "%Y-%m-%d").date()
    except ValueError:
        abort(400)
    summary = (request.form.get("summary") or "").strip()
    homework = (request.form.get("homework") or "").strip()
    if len(summary) > 10000 or len(homework) > 10000:
        abort(400)
    db.session.add(SchoolLesson(
        structure_id=teacher.structure_id, class_id=class_id,
        created_by_teacher_id=teacher.id, created_by_admin_id=None,
        subject=subject, title=title, summary=summary or None,
        homework=homework or None, lesson_date=lesson_date,
        published_at=None,
    ))
    db.session.commit()
    return redirect(url_for("school_teacher_portal.teacher_class", class_id=class_id), code=303)

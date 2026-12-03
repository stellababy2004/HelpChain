"""School-scoped teacher portal; invitation delivery remains disabled."""
from functools import wraps
from datetime import datetime, timezone

from flask import Blueprint, abort, redirect, render_template_string, request, session, url_for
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
    return render_template_string("""<!doctype html><html lang="bg"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Учителски портал · HelpChain</title><main style="max-width:680px;margin:4rem auto;font:1rem system-ui;padding:1rem"><h1>Учителски портал</h1><p>Достъпът е само с персонална покана от училището. Изпращането на покани още не е активирано.</p></main></html>""")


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
    return render_template_string("""<!doctype html><html lang="bg"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Моите класове</title><main style="max-width:720px;margin:3rem auto;font:1rem system-ui;padding:1rem"><h1>Моите класове</h1><p>Учител: {{ teacher.display_name }}</p><ul>{% for c in classes %}<li><a href="{{ url_for('school_teacher_portal.teacher_class', class_id=c.id) }}">{{ c.name }}</a></li>{% else %}<li>Няма разрешени класове.</li>{% endfor %}</ul><form method="post" action="{{ url_for('school_teacher_portal.teacher_logout') }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"><button>Изход</button></form></main></html>""", teacher=teacher, classes=classes)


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
    return render_template_string("""<!doctype html><html lang="bg"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Уроци · {{ school_class.name }}</title><main style="max-width:720px;margin:3rem auto;font:1rem system-ui;padding:1rem"><p><a href="{{ url_for('school_teacher_portal.teacher_home') }}">← Моите класове</a></p><h1>{{ school_class.name }}</h1><h2>Нов урок (чернова)</h2><form method="post" action="{{ url_for('school_teacher_portal.teacher_create_lesson', class_id=school_class.id) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"><p><label>Заглавие <input name="title" maxlength="200" required></label></p><p><label>Предмет <input name="subject" maxlength="120" required></label></p><p><label>Дата <input name="lesson_date" type="date" required></label></p><p><label>Описание <textarea name="summary" maxlength="10000"></textarea></label></p><p><label>Домашна работа <textarea name="homework" maxlength="10000"></textarea></label></p><button>Запази чернова</button></form><h2>Уроци</h2><ul>{% for lesson in lessons %}<li>{{ lesson.lesson_date }} · {{ lesson.subject }} — {{ lesson.title }} ({{ 'Публикуван' if lesson.published_at else 'Чернова' }}){% if not lesson.published_at and lesson.created_by_teacher_id == teacher.id %}<form method="post" action="{{ url_for('school_teacher_portal.teacher_publish_lesson', class_id=school_class.id, lesson_id=lesson.id) }}"><input type="hidden" name="csrf_token" value="{{ csrf_token() }}"><button>Публикувай</button></form>{% endif %}</li>{% else %}<li>Няма уроци.</li>{% endfor %}</ul></main></html>""", school_class=school_class, lessons=lessons, teacher=teacher)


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

"""Admin lesson deletion and durable private file cleanup."""

from backend.models import AdminUser, Structure, utc_now
from backend.helpchain_backend.src.models.school_lessons import (
    SchoolClass,
    SchoolLesson,
)
from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.models.school_file_deletion import SchoolFileDeletion
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher
from backend.helpchain_backend.src.services.school_object_storage import (
    private_object_key,
)


def _login(client, admin):
    with client.session_transaction() as state:
        state["_user_id"] = str(admin.id)
        state["user_id"] = admin.id
        state["admin_id"] = admin.id
        state["admin_user_id"] = admin.id
        state["role"] = admin.role
        state["is_authenticated"] = True
        state["is_admin"] = True
        state["admin_logged_in"] = True


def test_admin_delete_unfiled_lesson_and_reject_cross_tenant(client, session, app):
    own = Structure(name="Delete school", slug="delete-school")
    other = Structure(name="Delete other", slug="delete-other")
    session.add_all([own, other])
    session.flush()
    admin = AdminUser(
        username="delete-admin",
        email="delete-admin@test.local",
        password_hash="x",
        role="admin",
        structure_id=own.id,
        is_active=True,
    )
    klass = SchoolClass(structure_id=own.id, name="Own")
    foreign_class = SchoolClass(structure_id=other.id, name="Foreign")
    session.add_all([admin, klass, foreign_class])
    session.flush()
    lesson = SchoolLesson(
        structure_id=own.id,
        class_id=klass.id,
        created_by_admin_id=admin.id,
        subject="Math",
        title="Delete me",
        lesson_date=utc_now().date(),
    )
    foreign = SchoolLesson(
        structure_id=other.id,
        class_id=foreign_class.id,
        created_by_admin_id=admin.id,
        subject="Math",
        title="Keep me",
        lesson_date=utc_now().date(),
    )
    session.add_all([lesson, foreign])
    session.commit()
    own_id, foreign_id = lesson.id, foreign.id
    admin_client = app.test_client()
    _login(admin_client, admin)
    base = "/admin/parent-communications/lessons/"
    assert admin_client.post(base + str(foreign_id) + "/delete").status_code == 404
    assert session.get(SchoolLesson, foreign_id) is not None
    assert admin_client.post(base + str(own_id) + "/delete").status_code == 303
    assert session.get(SchoolLesson, own_id) is None
    assert session.get(SchoolLesson, foreign_id) is not None
    anonymous = app.test_client()
    assert anonymous.post(base + str(foreign_id) + "/delete").status_code in (
        302,
        401,
        403,
        404,
    )
    assert session.get(SchoolLesson, foreign_id) is not None


def test_admin_delete_refuses_lesson_with_private_pdf(client, session, app):
    school = Structure(name="Protected school", slug="protected-school")
    session.add(school)
    session.flush()
    admin = AdminUser(
        username="protected-admin",
        email="protected-admin@test.local",
        password_hash="x",
        role="admin",
        structure_id=school.id,
        is_active=True,
    )
    klass = SchoolClass(structure_id=school.id, name="Class")
    teacher = SchoolTeacher(
        structure_id=school.id,
        email="protected-teacher@test.invalid",
        display_name="Teacher",
        is_active=True,
    )
    session.add_all([admin, klass, teacher])
    session.flush()
    lesson = SchoolLesson(
        structure_id=school.id,
        class_id=klass.id,
        created_by_admin_id=admin.id,
        subject="Math",
        title="Protected",
        lesson_date=utc_now().date(),
    )
    session.add(lesson)
    session.flush()
    item = SchoolPrivateLessonFile(
        structure_id=school.id,
        lesson_id=lesson.id,
        uploaded_by_teacher_id=teacher.id,
        label="PDF",
        object_key=private_object_key(
            structure_id=school.id, lesson_id=lesson.id, content_type="application/pdf"
        ),
        content_type="application/pdf",
        size_bytes=20,
    )
    session.add(item)
    session.commit()
    admin_client = app.test_client()
    _login(admin_client, admin)
    response = admin_client.post(
        f"/admin/parent-communications/lessons/{lesson.id}/delete"
    )
    assert response.status_code == 409
    assert session.get(SchoolLesson, lesson.id) is not None
    assert session.get(SchoolPrivateLessonFile, item.id) is not None
    assert (
        SchoolFileDeletion.query.filter_by(
            structure_id=school.id, lesson_id=lesson.id
        ).count()
        == 0
    )
    page = admin_client.get("/admin/parent-communications/lessons")
    assert page.status_code == 200
    assert f"/lessons/{lesson.id}/delete".encode() not in page.data
    assert (
        "Suppression bloqu?e".encode() in page.data
        or "??????????? ? ?????????".encode() in page.data
    )

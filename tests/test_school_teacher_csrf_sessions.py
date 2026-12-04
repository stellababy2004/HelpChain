"""Teacher session isolation and actual CSRF middleware regression tests."""
import re
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_session_isolation_and_csrf(app, client, session):
    school = Structure(name="CSRF teacher school", slug="csrf-teacher-school")
    session.add(school)
    session.flush()
    teacher = SchoolTeacher(structure_id=school.id, email="csrf-teacher@test.invalid", display_name="CSRF teacher", is_active=True)
    school_class = SchoolClass(structure_id=school.id, name="Class A")
    admin = AdminUser(username="csrf-teacher-admin", email="csrf-admin@test.invalid", password_hash="x", role="admin", structure_id=school.id, is_active=True)
    session.add_all([teacher, school_class, admin])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=school_class.id))
    session.commit()
    with client.session_transaction() as state:
        state["parent_contact_id"] = 42
        state["parent_structure_id"] = school.id
        state["admin_user_id"] = admin.id
    raw = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + raw).status_code == 303
    with client.session_transaction() as state:
        assert state["school_teacher_id"] == teacher.id
        assert "parent_contact_id" not in state
        assert "admin_user_id" not in state
    app.config["WTF_CSRF_ENABLED"] = True
    create_path = f"/teachers/classes/{school_class.id}/lessons/create"
    data = {"title": "Synthetic", "subject": "Reading", "lesson_date": "2026-12-03"}
    assert client.post(create_path, data=data).status_code == 400
    assert client.post(create_path, data={**data, "csrf_token": "invalid"}).status_code == 400
    page = client.get(f"/teachers/classes/{school_class.id}")
    assert page.status_code == 200
    match = re.search(rb'name="csrf_token" value="([^"]+)"', page.data)
    assert match, "Teacher form must render a CSRF token"
    csrf = match.group(1).decode()
    assert client.post(create_path, data={**data, "csrf_token": csrf}).status_code == 303
    lesson = SchoolLesson.query.one()
    publish = f"/teachers/classes/{school_class.id}/lessons/{lesson.id}/publish"
    assert client.post(publish).status_code == 400
    assert client.post(publish, data={"csrf_token": csrf}).status_code == 303
    assert lesson.published_at is not None
    assert client.post("/teachers/logout").status_code == 400
    assert client.post("/teachers/logout", data={"csrf_token": csrf}).status_code == 303
    assert client.get("/teachers/home").status_code == 303
    assert client.post(create_path, data={**data, "csrf_token": csrf}).status_code in (303, 400)

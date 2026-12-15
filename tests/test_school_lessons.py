"""School lesson draft creation and cross-tenant access regression tests."""
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson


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
        state["admin_auth_version"] = admin.auth_version


def test_lessons_are_admin_only(client):
    response = client.get("/admin/parent-communications/lessons")
    assert response.status_code in {302, 303, 401, 403, 404}


def test_class_and_draft_scoped_to_school(client, session):
    a = Structure(name="Lesson School A", slug="lesson-school-a")
    b = Structure(name="Lesson School B", slug="lesson-school-b")
    session.add_all([a, b])
    session.flush()
    admin = AdminUser(username="lesson-school-admin", email="lesson-school-admin@test.local",
                      password_hash="x", role="admin", structure_id=a.id, is_active=True)
    session.add(admin)
    session.commit()
    _login(client, admin)
    base = "/admin/parent-communications/lessons"
    assert client.post(base + "/classes", data={"name": "First grade"}).status_code == 303
    own = SchoolClass.query.filter_by(structure_id=a.id, name="First grade").one()
    foreign = SchoolClass(structure_id=b.id, name="Other school class")
    session.add(foreign)
    session.commit()
    payload = {"class_id": str(foreign.id), "title": "Foreign lesson",
               "subject": "Reading", "lesson_date": "2026-12-02"}
    assert client.post(base + "/create", data=payload).status_code == 404
    assert SchoolLesson.query.count() == 0
    payload["class_id"] = str(own.id)
    payload["title"] = "Example lesson"
    payload["homework"] = "Example exercise"
    assert client.post(base + "/create", data=payload).status_code == 303
    lesson = SchoolLesson.query.one()
    assert lesson.structure_id == a.id
    assert lesson.class_id == own.id
    assert lesson.published_at is None
    assert client.get(base).status_code == 200

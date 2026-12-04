from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.models.school_class_membership import SchoolClassParentMembership
from tests.test_school_lessons import _login


def _parent_login(client, parent):
    with client.session_transaction() as state:
        state["parent_contact_id"] = parent.id
        state["parent_structure_id"] = parent.structure_id
        state["parent_authenticated"] = True


def test_publish_visibility_and_cross_school_block(client, session):
    one = Structure(name="Lesson flow A", slug="lesson-flow-a")
    two = Structure(name="Lesson flow B", slug="lesson-flow-b")
    session.add_all([one, two]); session.flush()
    admin = AdminUser(username="flow-admin", email="flow-admin@test.local", password_hash="x",
                      role="admin", structure_id=one.id, is_active=True)
    p1 = ParentContact(structure_id=one.id, email="flow-one@test.local")
    p2 = ParentContact(structure_id=one.id, email="flow-two@test.local")
    p3 = ParentContact(structure_id=two.id, email="flow-three@test.local")
    session.add_all([admin, p1, p2, p3]); session.commit()
    _login(client, admin)
    base = "/admin/parent-communications/lessons"
    assert client.post(base + "/classes", data={"name": "First grade"}).status_code == 303
    cls = SchoolClass.query.filter_by(structure_id=one.id).one()
    assert client.post(base + "/memberships", data={"class_id": cls.id, "parent_contact_id": p3.id}).status_code == 404
    assert client.post(base + "/memberships", data={"class_id": cls.id, "parent_contact_id": p1.id}).status_code == 303
    payload = {"class_id": cls.id, "title": "Synthetic lesson secret",
               "subject": "Reading", "lesson_date": "2026-12-02", "homework": "Synthetic homework"}
    assert client.post(base + "/create", data=payload).status_code == 303
    lesson = SchoolLesson.query.filter_by(structure_id=one.id).one()
    _parent_login(client, p1)
    assert b"Synthetic lesson secret" not in client.get("/parents/lessons").data
    _login(client, admin)
    assert client.post(base + f"/{lesson.id}/publish").status_code == 303
    _parent_login(client, p1)
    assert b"Synthetic lesson secret" in client.get("/parents/lessons").data
    _parent_login(client, p2)
    assert b"Synthetic lesson secret" not in client.get("/parents/lessons").data
    _parent_login(client, p3)
    assert b"Synthetic lesson secret" not in client.get("/parents/lessons").data
    assert SchoolClassParentMembership.query.count() == 1

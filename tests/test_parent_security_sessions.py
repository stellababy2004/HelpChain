"""Parent session and tenant security regression tests."""
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import (
    AnnouncementRecipient, ParentContact, SchoolAnnouncement,
)


def _parent_login(client, parent):
    with client.session_transaction() as state:
        state["parent_contact_id"] = parent.id
        state["parent_structure_id"] = parent.structure_id
        state["parent_authenticated"] = True


def test_cross_tenant_parent_home_is_scoped(client, session):
    first = Structure(name="First school", slug="parent-security-first")
    second = Structure(name="Second school", slug="parent-security-second")
    session.add_all([first, second])
    session.flush()
    admin = AdminUser(username="parent-security-admin", email="parent-security-admin@test.local",
                      password_hash="x", role="admin", structure=second)
    parent_first = ParentContact(structure_id=first.id, email="first@test.local")
    parent_second = ParentContact(structure_id=second.id, email="second@test.local")
    session.add_all([admin, parent_first, parent_second])
    session.flush()
    announcement = SchoolAnnouncement(structure_id=second.id, created_by_admin_id=admin.id,
                                      title="SECOND_SCHOOL_PRIVATE_MARKER", body="Private synthetic text")
    session.add(announcement)
    session.flush()
    session.add(AnnouncementRecipient(announcement_id=announcement.id, parent_contact_id=parent_second.id))
    session.commit()
    _parent_login(client, parent_first)
    response = client.get("/parents/home")
    assert response.status_code == 200
    assert b"SECOND_SCHOOL_PRIVATE_MARKER" not in response.data
    assert client.post(f"/parents/announcements/{announcement.id}/ack").status_code == 404


def test_parent_session_cannot_access_admin_or_ops(client, session):
    school = Structure(name="Parent-only school", slug="parent-security-session")
    session.add(school)
    session.flush()
    parent = ParentContact(structure_id=school.id, email="parent-only@test.local")
    session.add(parent)
    session.commit()
    _parent_login(client, parent)
    for path in ("/admin/", "/admin/parent-communications/", "/ops/workspace"):
        response = client.get(path)
        assert response.status_code in {302, 303, 401, 403, 404}, (path, response.status_code)
        assert response.status_code != 200, path

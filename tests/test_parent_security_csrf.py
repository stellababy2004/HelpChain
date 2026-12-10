"""CSRF integration tests with the real CSRF middleware enabled."""
import re

from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import (
    AnnouncementRecipient, ParentContact, SchoolAnnouncement,
)
def _parent_session(client, contact):
    with client.session_transaction() as state:
        state["parent_contact_id"] = contact.id
        state["parent_structure_id"] = contact.structure_id
        state["parent_authenticated"] = True


def test_parent_ack_requires_real_csrf_token(app, client, session):
    structure = Structure(name="CSRF school", slug="csrf-school")
    session.add(structure)
    session.flush()
    admin = AdminUser(username="csrf-admin", email="csrf-admin@test.local",
                      password_hash="x", role="admin", structure=structure)
    parent = ParentContact(structure_id=structure.id, email="csrf-parent@test.local")
    session.add_all([admin, parent])
    session.flush()
    announcement = SchoolAnnouncement(
        structure_id=structure.id, created_by_admin_id=admin.id,
        title="Synthetic announcement", body="Synthetic body")
    session.add(announcement)
    session.flush()
    recipient = AnnouncementRecipient(
        announcement_id=announcement.id, parent_contact_id=parent.id)
    session.add(recipient)
    session.commit()
    _parent_session(client, parent)
    app.config["WTF_CSRF_ENABLED"] = True
    path = f"/parents/announcements/{announcement.id}/ack"
    assert client.post(path).status_code == 400
    assert client.post(path, data={"csrf_token": "invalid"}).status_code == 400
    page = client.get("/parents/home")
    assert page.status_code == 200
    match = re.search(rb'name=csrf_token value=[\'"]([^\'"]+)', page.data)
    assert match is not None, "Expected CSRF token in rendered parent form"
    response = client.post(path, data={"csrf_token": match.group(1).decode()})
    assert response.status_code == 303
    session.refresh(recipient)
    assert recipient.acknowledged_at is not None

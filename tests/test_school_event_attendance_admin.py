"""School attendance summary is private and tenant-scoped."""

from datetime import UTC, datetime

from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import (
    EventRecipient,
    ParentContact,
    SchoolEvent,
)


def _login(client, admin):
    with client.session_transaction() as state:
        state.update(
            {
                "_user_id": str(admin.id),
                "admin_user_id": admin.id,
                "admin_logged_in": True,
                "admin_auth_version": admin.auth_version,
                "is_authenticated": True,
                "is_admin": True,
                "role": "admin",
            }
        )


def test_attendance_summary_is_scoped_and_shows_rsvp(client, session, app):
    school_a = Structure(name="Attendance A", slug="attendance-a")
    school_b = Structure(name="Attendance B", slug="attendance-b")
    session.add_all([school_a, school_b])
    session.flush()
    admin_a = AdminUser(
        username="attendance_a",
        email="attendance-a@test.local",
        password_hash="x",
        role="admin",
        is_active=True,
        structure_id=school_a.id,
    )
    admin_b = AdminUser(
        username="attendance_b",
        email="attendance-b@test.local",
        password_hash="x",
        role="admin",
        is_active=True,
        structure_id=school_b.id,
    )
    session.add_all([admin_a, admin_b])
    session.flush()
    a_yes = ParentContact(structure_id=school_a.id, email="yes-a@test.local")
    a_no = ParentContact(structure_id=school_a.id, email="no-a@test.local")
    a_pending = ParentContact(structure_id=school_a.id, email="pending-a@test.local")
    b_parent = ParentContact(structure_id=school_b.id, email="private-b@test.local")
    session.add_all([a_yes, a_no, a_pending, b_parent])
    session.flush()
    when = datetime(2026, 12, 8, 18, tzinfo=UTC)
    event_a = SchoolEvent(
        structure_id=school_a.id,
        created_by_admin_id=admin_a.id,
        title="School A meeting",
        starts_at=when,
    )
    event_b = SchoolEvent(
        structure_id=school_b.id,
        created_by_admin_id=admin_b.id,
        title="School B private meeting",
        starts_at=when,
    )
    session.add_all([event_a, event_b])
    session.flush()
    session.add_all(
        [
            EventRecipient(
                event_id=event_a.id, parent_contact_id=a_yes.id, response="yes"
            ),
            EventRecipient(
                event_id=event_a.id, parent_contact_id=a_no.id, response="no"
            ),
            EventRecipient(event_id=event_a.id, parent_contact_id=a_pending.id),
            EventRecipient(
                event_id=event_b.id, parent_contact_id=b_parent.id, response="yes"
            ),
        ]
    )
    session.commit()

    _login(client, admin_a)
    response = client.get("/admin/parent-communications/?lang=bg")
    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Присъствие на събития" in body
    assert "School A meeting" in body
    assert "Да: 1" in body and "Не: 1" in body and "Без отговор: 1" in body
    assert "yes-a@test.local" in body and "no-a@test.local" in body
    assert "pending-a@test.local" in body
    assert "School B private meeting" not in body
    assert "private-b@test.local" not in body

    # The other tenant's title and recipient never appear in school A's view.


def test_attendance_summary_denies_anonymous(client):
    assert client.get("/admin/parent-communications/").status_code in {
        302,
        303,
        401,
        403,
        404,
    }

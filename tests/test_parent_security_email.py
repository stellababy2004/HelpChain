"""Fail-closed parent invitation delivery tests: no network or external mail."""
from unittest.mock import patch

from backend.models import Structure
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.routes.parent_portal import _queue_invitation


def test_parent_invitation_does_not_enqueue_email_by_default(app, session):
    school = Structure(name="No-email school", slug="parent-no-email-school")
    session.add(school)
    session.flush()
    contact = ParentContact(structure_id=school.id, email="no-email@test.local",
                            preferred_locale="bg")
    session.add(contact)
    session.commit()
    assert app.config.get("PARENT_COMMUNICATION_EMAIL_ENABLED", False) is False
    with app.test_request_context("/admin/parent-communications/"):
        with patch("backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification") as enqueue:
            _queue_invitation(contact, "synthetic-secret-never-send")
            enqueue.assert_not_called()

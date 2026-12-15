from unittest.mock import patch

from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from tests.test_school_lessons import _login


def test_reinvite_existing_parent(client, session, app):
    own = Structure(name="Invite school", slug="invite-school")
    other = Structure(name="Other invite school", slug="other-invite-school")
    session.add_all([own, other])
    session.flush()
    admin = AdminUser(
        username="invite-admin",
        email="admin@example.invalid",
        password_hash="x",
        role="admin",
        structure_id=own.id,
        is_active=True,
    )
    contact = ParentContact(
        structure_id=own.id, email="parent@example.invalid", preferred_locale="bg"
    )
    inactive = ParentContact(
        structure_id=own.id, email="inactive@example.invalid", is_active=False
    )
    foreign = ParentContact(structure_id=other.id, email="foreign@example.invalid")
    session.add_all([admin, contact, inactive, foreign])
    session.commit()
    _login(client, admin)
    base = "/admin/parent-communications/contacts"
    path = f"{base}/{contact.id}/invite"
    assert path.encode() in client.get("/admin/parent-communications/?lang=fr").data
    target = "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification"
    with patch(target, return_value=(None, True)) as enqueue:
        assert client.post(f"{base}/{foreign.id}/invite").status_code == 404
        assert client.post(f"{base}/{inactive.id}/invite").status_code == 404
        assert client.post(path).status_code == 303
        enqueue.assert_not_called()
        app.config.update(
            PARENT_COMMUNICATION_EMAIL_ENABLED=True,
            PARENT_COMMUNICATION_EMAIL_ALLOWLIST="parent@example.invalid",
        )
        app.config["WTF_CSRF_ENABLED"] = True
        assert client.post(path).status_code == 400
        enqueue.assert_not_called()
        app.config["WTF_CSRF_ENABLED"] = False
        assert client.post(path).status_code == 303
        enqueue.assert_called_once()
        assert enqueue.call_args.kwargs["recipient"] == contact.email
        assert enqueue.call_args.kwargs["context"]["locale"] == "bg"
        assert "parent_link" not in enqueue.call_args.kwargs["context"]
    assert ParentContact.query.count() == 3

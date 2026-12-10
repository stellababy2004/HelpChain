from datetime import timedelta
import hashlib

import pytest

from backend.models import AdminUser, Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import (
    AnnouncementRecipient, EventRecipient, ParentAccessToken, ParentContact,
    SchoolAnnouncement, SchoolEvent,
)


def _seed(session):
    one = Structure(name="School one", slug="school-one")
    two = Structure(name="School two", slug="school-two")
    admin = AdminUser(username="school-admin", email="school-admin@test.local", password_hash="x", role="admin", structure=one)
    session.add_all([one, two, admin]); session.flush()
    p1 = ParentContact(structure_id=one.id, email="parent-one@test.local")
    p2 = ParentContact(structure_id=one.id, email="parent-two@test.local")
    p3 = ParentContact(structure_id=two.id, email="parent-three@test.local")
    session.add_all([p1, p2, p3]); session.commit()
    return one, two, admin, p1, p2, p3


def _parent_session(client, contact):
    with client.session_transaction() as state:
        state["parent_contact_id"] = contact.id
        state["parent_structure_id"] = contact.structure_id
        state["parent_authenticated"] = True


def test_parent_object_and_tenant_isolation(client, session):
    one, two, admin, p1, p2, p3 = _seed(session)
    announcement = SchoolAnnouncement(structure_id=one.id, created_by_admin_id=admin.id, title="A", body="B")
    event = SchoolEvent(structure_id=one.id, created_by_admin_id=admin.id, title="E", starts_at=utc_now())
    session.add_all([announcement, event]); session.flush()
    session.add_all([AnnouncementRecipient(announcement_id=announcement.id, parent_contact_id=p1.id), EventRecipient(event_id=event.id, parent_contact_id=p1.id)]); session.commit()
    _parent_session(client, p2)
    assert client.post(f"/parents/announcements/{announcement.id}/ack").status_code == 404
    assert client.post(f"/parents/events/{event.id}/rsvp", data={"response": "yes"}).status_code == 404
    assert client.get("/admin/").status_code in {302, 303}


def test_parent_self_service_disabled_by_default(client, session):
    _, _, _, parent, _, _ = _seed(session)
    response = client.post("/parents/request-link", data={"email": parent.email})
    assert response.status_code == 200
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id).count() == 0
    assert client.get("/parents/").status_code == 200


def test_parent_self_service_unknown_and_duplicate_email(client, session, app, monkeypatch):
    one, two, _, p1, _, p3 = _seed(session)
    app.config["PARENT_COMMUNICATION_SELF_SERVICE_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = p1.email
    sent = []
    monkeypatch.setattr("backend.helpchain_backend.src.routes.parent_portal._queue_invitation",
                        lambda contact, raw: sent.append(contact.id))
    assert client.post("/parents/request-link", data={"email": "unknown@test.local"}).status_code == 200
    assert sent == []
    p3.email = p1.email
    session.commit()
    assert client.post("/parents/request-link", data={"email": p1.email}).status_code == 200
    assert sent == []


@pytest.mark.parametrize(
    ("delivery_result", "expected_outcome"),
    [((object(), True), "accepted"), ((object(), False), "not_accepted")],
)
def test_parent_self_service_records_privacy_safe_delivery_outcome(
    client, session, app, monkeypatch, caplog, delivery_result, expected_outcome
):
    _, _, _, parent, _, _ = _seed(session)
    app.config["PARENT_COMMUNICATION_SELF_SERVICE_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = parent.email
    monkeypatch.setattr(
        "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification",
        lambda **_kwargs: delivery_result,
    )

    response = client.post("/parents/request-link", data={"email": parent.email})

    assert response.status_code == 200
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id).count() == 1
    assert f"outcome={expected_outcome}" in caplog.text
    assert parent.email not in caplog.text


def test_parent_self_service_records_delivery_exception_without_leaking_recipient(
    client, session, app, monkeypatch, caplog
):
    _, _, _, parent, _, _ = _seed(session)
    app.config["PARENT_COMMUNICATION_SELF_SERVICE_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = parent.email

    def raise_delivery_error(**_kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(
        "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification",
        raise_delivery_error,
    )

    response = client.post("/parents/request-link", data={"email": parent.email})

    assert response.status_code == 200
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id).count() == 1
    assert "error_type=RuntimeError" in caplog.text
    assert parent.email not in caplog.text


def test_parent_self_service_rate_limit_is_enforced(client):
    responses = [
        client.post("/parents/request-link", data={"email": "unknown@test.local"})
        for _ in range(4)
    ]

    assert [response.status_code for response in responses[:3]] == [200, 200, 200]
    assert responses[3].status_code == 429


def test_magic_link_expiry_and_replay(client, session):
    one, _, _, p1, _, _ = _seed(session)
    raw = "synthetic-token"
    expired = ParentAccessToken(parent_contact_id=p1.id, structure_id=one.id, token_hash=hashlib.sha256(raw.encode()).hexdigest(), expires_at=utc_now() - timedelta(seconds=1))
    session.add(expired); session.commit()
    assert client.get(f"/parents/access/{raw}").status_code == 400
    raw2 = "synthetic-token-two"
    token = ParentAccessToken(parent_contact_id=p1.id, structure_id=one.id, token_hash=hashlib.sha256(raw2.encode()).hexdigest(), expires_at=utc_now() + timedelta(hours=1))
    session.add(token); session.commit()
    assert client.get(f"/parents/access/{raw2}").status_code == 303
    assert client.get(f"/parents/access/{raw2}").status_code == 400


@pytest.mark.parametrize("delivered", [True, False])
def test_parent_invitation_returns_actual_delivery_result(session, app, monkeypatch, delivered):
    from backend.helpchain_backend.src.routes.parent_portal import _queue_invitation
    _, _, _, parent, _, _ = _seed(session)
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = parent.email
    monkeypatch.setattr(
        "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification",
        lambda **_kwargs: (None, delivered),
    )
    with app.test_request_context("/admin/parent-communications/"):
        assert _queue_invitation(parent, "synthetic-test-token") is delivered


def test_parent_invitation_disabled_does_not_send(session, app, monkeypatch):
    from backend.helpchain_backend.src.routes.parent_portal import _queue_invitation
    _, _, _, parent, _, _ = _seed(session)
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = False
    monkeypatch.setattr(
        "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification",
        lambda **_kwargs: pytest.fail("mail must not be sent"),
    )
    with app.test_request_context("/admin/parent-communications/"):
        assert _queue_invitation(parent, "synthetic-test-token") is False

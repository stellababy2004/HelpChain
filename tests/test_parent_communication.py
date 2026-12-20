from datetime import UTC, timedelta
import hashlib
import json
from urllib.parse import urlparse

import pytest

from backend.models import AdminUser, NotificationJob, Structure, utc_now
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
                        lambda contact: sent.append(contact.id))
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
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id).count() == 0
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
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id).count() == 0
    assert "error_type=RuntimeError" in caplog.text
    assert parent.email not in caplog.text


def test_parent_self_service_rate_limit_is_enforced(client):
    responses = [
        client.post("/parents/request-link", data={"email": "unknown@test.local"})
        for _ in range(31)
    ]

    assert [response.status_code for response in responses[:30]] == [200] * 30
    assert responses[30].status_code == 429


def test_magic_link_expiry_and_replay(client, session):
    one, _, _, p1, _, _ = _seed(session)
    raw = "synthetic-token"
    expired = ParentAccessToken(parent_contact_id=p1.id, structure_id=one.id, token_hash=hashlib.sha256(raw.encode()).hexdigest(), expires_at=utc_now() - timedelta(seconds=1))
    session.add(expired); session.commit()
    assert client.get(f"/parents/access/{raw}").status_code == 400
    session.refresh(p1)
    assert p1.last_login_at is None
    raw2 = "synthetic-token-two"
    token = ParentAccessToken(parent_contact_id=p1.id, structure_id=one.id, token_hash=hashlib.sha256(raw2.encode()).hexdigest(), expires_at=utc_now() + timedelta(hours=1))
    session.add(token); session.commit()
    assert client.get(f"/parents/access/{raw2}").status_code == 303
    session.refresh(p1)
    first_login = p1.last_login_at
    assert first_login is not None
    assert client.get(f"/parents/access/{raw2}").status_code == 400
    session.refresh(p1)
    assert p1.last_login_at == first_login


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
        assert _queue_invitation(parent) is delivered


def test_parent_invitation_disabled_does_not_send(session, app, monkeypatch):
    from backend.helpchain_backend.src.routes.parent_portal import _queue_invitation
    _, _, _, parent, _, _ = _seed(session)
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = False
    monkeypatch.setattr(
        "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification",
        lambda **_kwargs: pytest.fail("mail must not be sent"),
    )
    with app.test_request_context("/admin/parent-communications/"):
        assert _queue_invitation(parent) is False


def _parent_access_job(session, parent, *, last_error=None):
    now = utc_now()
    job = NotificationJob(
        channel="email",
        event_type="parent_access",
        recipient=parent.email,
        subject="HelpChain",
        payload_json=json.dumps({
            "template": "emails/parent_magic_link_fr.html",
            "context": {"parent_contact_id": parent.id, "locale": "fr"},
            "purpose": "parent_access",
        }),
        structure_id=parent.structure_id,
        status="processing",
        attempts=0,
        max_attempts=3,
        next_retry_at=now,
        last_error=last_error,
        locked_at=now,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    session.commit()
    return job


def test_parent_access_job_payload_never_persists_raw_link_or_token(session, app, monkeypatch):
    from backend.helpchain_backend.src.routes.parent_portal import _queue_invitation
    from backend.helpchain_backend.src.services import notification_jobs

    _, _, _, parent, _, _ = _seed(session)
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = parent.email
    monkeypatch.setattr(notification_jobs, "deliver_notification_job", lambda job: False)

    with app.test_request_context("/admin/parent-communications/"):
        assert _queue_invitation(parent) is False

    job = NotificationJob.query.filter_by(event_type="parent_access").one()
    assert job.payload_json
    assert "parent_link" not in job.payload_json
    assert "access/" not in job.payload_json
    assert "token" not in job.payload_json
    assert json.loads(job.payload_json)["context"] == {
        "parent_contact_id": parent.id, "locale": "fr"
    }


def test_parent_access_worker_persists_only_hash_on_accepted_delivery(session, app, monkeypatch):
    from backend.helpchain_backend.src.services import notification_jobs
    from backend.mail_service import DELIVERY_ACCEPTED

    _, _, _, parent, _, _ = _seed(session)
    app.config["PUBLIC_BASE_URL"] = "https://school.example"
    job = _parent_access_job(session, parent)
    captured = {}
    monkeypatch.setattr(
        "backend.mail_service.send_notification_email",
        lambda *args, **_kwargs: captured.update(context=args[3]) or DELIVERY_ACCEPTED,
    )

    with app.test_request_context("/"):
        assert notification_jobs.deliver_notification_job(job) is True

    session.refresh(job)
    token = ParentAccessToken.query.filter_by(parent_contact_id=parent.id).one()
    raw = urlparse(captured["context"]["parent_link"]).path.rsplit("/", 1)[-1]
    assert job.status == "done"
    assert token.token_hash == hashlib.sha256(raw.encode("utf-8")).hexdigest()
    session.refresh(parent)
    assert parent.last_invitation_sent_at is not None
    assert parent.last_login_at is None
    assert raw not in job.payload_json
    assert "parent_link" not in job.payload_json
    assert token.expires_at.replace(tzinfo=UTC) > utc_now()


def test_parent_access_confirmed_failure_invalidates_only_its_token(session, app, monkeypatch):
    from backend.helpchain_backend.src.services import notification_jobs
    from backend.mail_service import DELIVERY_NOT_ACCEPTED

    one, _, _, parent, _, _ = _seed(session)
    app.config["PUBLIC_BASE_URL"] = "https://school.example"
    other = ParentContact(structure_id=one.id, email="other-parent@test.local")
    session.add(other)
    session.commit()
    other_token = ParentAccessToken(
        parent_contact_id=other.id, structure_id=one.id,
        token_hash=hashlib.sha256(b"other-token").hexdigest(),
        expires_at=utc_now() + timedelta(hours=1),
    )
    session.add(other_token)
    session.commit()
    job = _parent_access_job(session, parent)
    monkeypatch.setattr(
        "backend.mail_service.send_notification_email",
        lambda *_args, **_kwargs: DELIVERY_NOT_ACCEPTED,
    )

    with app.test_request_context("/"):
        assert notification_jobs.deliver_notification_job(job) is False

    session.refresh(job)
    token = ParentAccessToken.query.filter_by(parent_contact_id=parent.id).one()
    session.refresh(other_token)
    assert job.status == "pending"
    assert job.last_error == "delivery_not_accepted"
    assert token.used_at is not None
    assert other_token.used_at is None
    session.refresh(parent)
    assert parent.last_invitation_sent_at is None


def test_parent_access_ambiguous_retry_retains_previous_valid_link(session, app, monkeypatch):
    from backend.helpchain_backend.src.services import notification_jobs
    from backend.mail_service import DELIVERY_ACCEPTED, DELIVERY_AMBIGUOUS

    _, _, _, parent, _, _ = _seed(session)
    app.config["PUBLIC_BASE_URL"] = "https://school.example"
    job = _parent_access_job(session, parent)
    outcomes = iter((DELIVERY_AMBIGUOUS, DELIVERY_ACCEPTED))
    monkeypatch.setattr(
        "backend.mail_service.send_notification_email",
        lambda *_args, **_kwargs: next(outcomes),
    )

    with app.test_request_context("/"):
        assert notification_jobs.deliver_notification_job(job) is False
        session.refresh(job)
        assert job.status == "pending"
        session.refresh(parent)
        assert parent.last_invitation_sent_at is None
        # Retry must acquire a fresh lease, not merely flip the status.
        assert notification_jobs._claim_notification_job(job) is True
        assert notification_jobs.deliver_notification_job(job) is True

    session.refresh(parent)
    assert parent.last_invitation_sent_at is not None
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id, used_at=None).count() == 2


def test_parent_access_worker_rejects_cross_tenant_contact(session, app):
    from backend.helpchain_backend.src.services import notification_jobs

    _, _, _, _, _, other_tenant_parent = _seed(session)
    job = _parent_access_job(session, other_tenant_parent)
    job.structure_id = other_tenant_parent.structure_id - 1
    session.commit()

    with app.test_request_context("/"):
        assert notification_jobs.deliver_notification_job(job) is False

    assert ParentAccessToken.query.filter_by(parent_contact_id=other_tenant_parent.id).count() == 0


@pytest.mark.parametrize("base_url", ["", "http://school.example", "https://localhost", "https://user:pass@school.example"])
def test_parent_access_rejects_unsafe_base_url_before_token_persistence(session, app, monkeypatch, base_url):
    from backend.helpchain_backend.src.services import notification_jobs

    _, _, _, parent, _, _ = _seed(session)
    app.config["PUBLIC_BASE_URL"] = base_url
    job = _parent_access_job(session, parent)
    monkeypatch.setattr(
        "backend.mail_service.send_notification_email",
        lambda *_args, **_kwargs: pytest.fail("mail must not be sent"),
    )
    with app.app_context():
        assert notification_jobs.deliver_notification_job(job) is False
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id).count() == 0


def test_parent_mail_structured_result_is_opt_in_and_mock_safe(app, monkeypatch):
    from backend.mail_service import DELIVERY_NOT_ACCEPTED, send_notification_email

    monkeypatch.setenv("MAIL_MOCK", "true")
    with app.app_context():
        structured = send_notification_email(
            "structured-parent@test.local",
            "HelpChain",
            "emails/parent_magic_link_fr.html",
            {"parent_link": "https://example.test/parents/access/synthetic", "locale": "fr"},
            purpose="parent_access",
            require_actual_delivery=True,
            structured_result=True,
        )
        legacy = send_notification_email(
            "legacy-parent@test.local",
            "HelpChain",
            "emails/parent_magic_link_fr.html",
            {"parent_link": "https://example.test/parents/access/synthetic", "locale": "fr"},
            purpose="parent_access_legacy_test",
        )

    assert structured == DELIVERY_NOT_ACCEPTED
    assert legacy is True


def _resend_response(status_code):
    return type("ResendResponse", (), {"status_code": status_code})()


def _smtp_auth_failure(*_args, **_kwargs):
    raise AssertionError("SMTP fallback must not run")


def test_parent_resend_timeout_is_ambiguous_without_smtp_fallback(app, monkeypatch):
    import requests
    from backend import mail_service

    monkeypatch.delenv("MAIL_MOCK", raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "synthetic-resend-key")
    monkeypatch.setattr(mail_service.requests, "post", lambda *_args, **_kwargs: (_ for _ in ()).throw(requests.Timeout()))
    monkeypatch.setattr(mail_service.smtplib, "SMTP", _smtp_auth_failure)
    with app.app_context():
        outcome = mail_service.send_notification_email(
            "resend-timeout-parent@test.local", "HelpChain",
            "emails/parent_magic_link_fr.html",
            {"parent_link": "https://example.test/parents/access/synthetic", "locale": "fr"},
            purpose="parent_access", require_actual_delivery=True, structured_result=True,
        )
    assert outcome == mail_service.DELIVERY_AMBIGUOUS


def test_parent_resend_exception_is_ambiguous_without_smtp_fallback(app, monkeypatch):
    from backend import mail_service

    monkeypatch.delenv("MAIL_MOCK", raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "synthetic-resend-key")
    monkeypatch.setattr(mail_service.requests, "post", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("network")))
    monkeypatch.setattr(mail_service.smtplib, "SMTP", _smtp_auth_failure)
    with app.app_context():
        outcome = mail_service.send_notification_email(
            "resend-exception-parent@test.local", "HelpChain",
            "emails/parent_magic_link_fr.html",
            {"parent_link": "https://example.test/parents/access/synthetic", "locale": "fr"},
            purpose="parent_access", require_actual_delivery=True, structured_result=True,
        )
    assert outcome == mail_service.DELIVERY_AMBIGUOUS


def test_parent_resend_rejection_can_fall_back_to_confirmed_smtp_failure(app, monkeypatch):
    import smtplib
    from backend import mail_service

    class AuthFailingSmtp:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def starttls(self):
            return None

        def login(self, *_args):
            raise smtplib.SMTPAuthenticationError(535, b"synthetic")

    monkeypatch.delenv("MAIL_MOCK", raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "synthetic-resend-key")
    monkeypatch.setattr(mail_service.requests, "post", lambda *_args, **_kwargs: _resend_response(422))
    monkeypatch.setattr(mail_service.smtplib, "SMTP", lambda *_args, **_kwargs: AuthFailingSmtp())
    app.config.update(MAIL_SERVER="smtp.test", MAIL_PORT=587, MAIL_USERNAME="user", MAIL_PASSWORD="pass")
    with app.app_context():
        outcome = mail_service.send_notification_email(
            "resend-rejected-parent@test.local", "HelpChain",
            "emails/parent_magic_link_fr.html",
            {"parent_link": "https://example.test/parents/access/synthetic", "locale": "fr"},
            purpose="parent_access", require_actual_delivery=True, structured_result=True,
        )
    assert outcome == mail_service.DELIVERY_NOT_ACCEPTED


def test_non_parent_resend_timeout_retains_boolean_smtp_fallback(app, monkeypatch):
    import requests
    import smtplib
    from backend import mail_service

    class AuthFailingSmtp:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def login(self, *_args):
            raise smtplib.SMTPAuthenticationError(535, b"synthetic")

    monkeypatch.delenv("MAIL_MOCK", raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "synthetic-resend-key")
    monkeypatch.setattr(mail_service.requests, "post", lambda *_args, **_kwargs: (_ for _ in ()).throw(requests.Timeout()))
    monkeypatch.setattr(mail_service.smtplib, "SMTP", lambda *_args, **_kwargs: AuthFailingSmtp())
    app.config.update(MAIL_SERVER="smtp.test", MAIL_PORT=587, MAIL_USERNAME="user", MAIL_PASSWORD="pass")
    with app.app_context():
        outcome = mail_service.send_notification_email(
            "legacy-timeout@test.local", "HelpChain", "emails/parent_magic_link_fr.html",
            {"parent_link": "https://example.test/parents/access/synthetic", "locale": "fr"},
            purpose="legacy_timeout_test",
        )
    assert outcome is False


def test_parent_access_inflight_expired_lease_does_not_duplicate_delivery(session, app, monkeypatch):
    from datetime import timedelta
    from sqlalchemy import update
    from backend.helpchain_backend.src.services import notification_jobs
    from backend.mail_service import DELIVERY_ACCEPTED
    from backend.models import utc_now

    _, _, _, parent, _, _ = _seed(session)
    app.config["PUBLIC_BASE_URL"] = "https://school.example"
    job = _parent_access_job(session, parent)
    # The fixture already represents an in-flight processing job.
    sends = []

    def synthetic_send(*_args, **_kwargs):
        sends.append(True)
        if len(sends) == 1:
            # First worker is still inside the external send operation.
            session.execute(
                update(NotificationJob).where(NotificationJob.id == job.id)
                .values(locked_at=utc_now() - timedelta(minutes=21))
                .execution_options(synchronize_session=False)
            )
            session.commit()
            assert notification_jobs.process_pending_notifications(limit=10)["sent"] == 0
        return DELIVERY_ACCEPTED

    monkeypatch.setattr("backend.mail_service.send_notification_email", synthetic_send)
    with app.test_request_context("/"):
        assert notification_jobs.deliver_notification_job(job) is True

    session.refresh(job)
    assert job.status == "done"
    assert len(sends) == 1
    assert ParentAccessToken.query.filter_by(parent_contact_id=parent.id, used_at=None).count() == 1


def test_shared_school_ip_allows_distinct_parents(client, session, app, monkeypatch):
    one, _, _, p1, p2, _ = _seed(session)
    others = [ParentContact(structure_id=one.id, email=f"parent-{i}@test.local") for i in range(8)]
    session.add_all(others)
    session.commit()
    parents = [p1, p2, *others]
    app.config["PARENT_COMMUNICATION_SELF_SERVICE_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = True
    app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = ",".join(p.email for p in parents)
    queued = []
    monkeypatch.setattr("backend.helpchain_backend.src.routes.parent_portal._queue_invitation", lambda contact: queued.append(contact.id))
    for parent in parents:
        response = client.post("/parents/request-link", data={"email": parent.email}, environ_overrides={"REMOTE_ADDR": "192.0.2.10"})
        assert response.status_code == 200
    assert queued == [p.id for p in parents]

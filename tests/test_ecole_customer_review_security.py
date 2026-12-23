import time
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from flask_wtf.csrf import generate_csrf
from sqlalchemy import func, select

from backend.extensions import db
from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    enqueue,
    metadata,
    queue,
    review_audit,
)
from backend.models import utc_now
from tests.test_ecole_customer_queue import payload
from tests.test_professional_lead_access_control import (
    _login_admin,
    _make_admin,
    _make_structure,
)

HOST = "https://ecole.helpchain.live"


@pytest.fixture
def review_env(app, session, monkeypatch):
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_REVIEW", "true")

    app.config.update(
        MFA_ENABLED=True,
        REQUIRE_ADMIN_MFA=True,
        WTF_CSRF_ENABLED=True,
        WTF_CSRF_SSL_STRICT=True,
        ADMIN_MFA_STEPUP_TTL_SECONDS=600,
        MAIL_SUPPRESS_SEND=True,
    )

    structure = _make_structure(
        session,
        name="Synthetic School",
        slug="synthetic-review-school",
    )

    users = {}
    for name, role, scope in (
        ("global", "superadmin", None),
        ("school", "admin", structure.id),
        ("scoped", "superadmin", structure.id),
    ):
        users[name] = _make_admin(
            session,
            username="review_" + name,
            email=name + "@example.invalid",
            role=role,
            structure_id=scope,
        )

    session.commit()

    with app.app_context():
        engine = db.engine
        assert engine.dialect.name == "sqlite"
        metadata.create_all(engine)

        key = Fernet.generate_key()
        monkeypatch.setenv(
            "HC_ECOLE_CUSTOMER_ENCRYPTION_KEY",
            key.decode("ascii"),
        )

        rid = enqueue(
            engine,
            payload(),
            enabled=True,
            encryption_key=key,
            digest_key=__import__("secrets").token_bytes(32),
        )["request_id"]

    @app.get("/__test_customer_review_csrf")
    def test_token():
        from flask import current_app, g

        field = current_app.config.get("WTF_CSRF_FIELD_NAME", "csrf_token")
        g.pop(field, None)
        return generate_csrf()

    try:
        yield app, users, engine, rid
    finally:
        metadata.drop_all(engine)


def test_review_security(review_env, monkeypatch):
    app, users, engine, rid = review_env
    path = f"/admin/ecole/customer-requests/{rid}/review"

    def state():
        with engine.connect() as conn:
            status = conn.execute(
                select(queue.c.status).where(queue.c.request_id == rid)
            ).scalar_one()
            audits = conn.execute(
                select(func.count()).select_from(review_audit)
            ).scalar_one()
        return status, audits

    def attempt(
        role="global",
        changes=None,
        csrf=True,
        bearer=False,
        decision="APPROVED",
        dashboard=False,
        detail=False,
    ):
        client = app.test_client()
        user = users[role]
        with client.session_transaction(base_url=HOST) as sess:
            sess["_user_id"] = str(user.id)
            sess["_fresh"] = True
            sess["user_id"] = user.id
            sess["admin_id"] = user.id
            sess["admin_user_id"] = user.id
            sess["role"] = user.role
            sess["is_authenticated"] = True
            sess["is_admin"] = True
            sess["admin_logged_in"] = True
            sess["mfa_required"] = True
            sess[app.config.get("MFA_SESSION_KEY", "mfa_ok")] = True
            sess["mfa_ok_until"] = (utc_now() + timedelta(minutes=30)).isoformat()
            sess["admin_auth_version"] = int(user.auth_version or 1)
            sess["admin_mfa_last_verified"] = int(time.time())
            sess["admin_mfa_user_id"] = user.id

            for key, value in (changes or {}).items():
                if value is None:
                    sess.pop(key, None)
                else:
                    sess[key] = value

        with app.app_context():
            token_response = client.get(
                "/__test_customer_review_csrf",
                base_url=HOST,
                follow_redirects=False,
            )

        assert token_response.status_code == 200, (
            role,
            token_response.status_code,
            token_response.headers.get("Location"),
        )

        token = token_response.get_data(as_text=True)

        with client.session_transaction(base_url=HOST) as sess:
            field = app.config.get("WTF_CSRF_FIELD_NAME", "csrf_token")
            assert sess.get(field), (role, "CSRF_SESSION_TOKEN_MISSING")

        headers = {"Referer": HOST + "/admin/"}

        if csrf:
            headers["X-CSRFToken"] = token
        if bearer:
            headers["Authorization"] = "Bearer synthetic"

        with app.app_context():
            if detail:
                return client.get(
                    f"/admin/ecole/customer-requests/{rid}",
                    base_url=HOST,
                    headers=headers,
                    follow_redirects=False,
                )
            if dashboard:
                return client.get(
                    "/admin/ecole/customer-requests",
                    base_url=HOST,
                    headers=headers,
                    follow_redirects=False,
                )
            return client.post(
                path,
                base_url=HOST,
                headers=headers,
                json={"decision": decision},
                follow_redirects=False,
            )

    def denied(response, allowed):
        assert response.status_code in allowed, (
            response.status_code,
            response.headers.get("Location"),
        )
        assert state() == ("REVIEW_REQUIRED", 0)

    denied(attempt(role="school", dashboard=True), (403,))
    denied(attempt(role="scoped", dashboard=True), (403,))

    denied(
        attempt(
            dashboard=True, changes={"admin_mfa_last_verified": int(time.time()) - 601}
        ),
        (403,),
    )

    dashboard = attempt(dashboard=True)
    assert dashboard.status_code == 200
    assert dashboard.headers["Cache-Control"] == "no-store"

    html = dashboard.get_data(as_text=True)
    assert "Directeur commercial IA" in html
    assert "Nouvelles demandes" in html
    assert "Approuvees" in html
    assert "Refusees" in html
    assert "example.invalid" not in html
    assert state() == ("REVIEW_REQUIRED", 0)

    assert rid in html

    denied(attempt(role="school", detail=True), (403,))
    denied(attempt(role="scoped", detail=True), (403,))
    denied(
        attempt(
            detail=True, changes={"admin_mfa_last_verified": int(time.time()) - 601}
        ),
        (403,),
    )

    import os

    key = os.environ["HC_ECOLE_CUSTOMER_ENCRYPTION_KEY"]

    monkeypatch.delenv("HC_ECOLE_CUSTOMER_ENCRYPTION_KEY")
    denied(attempt(detail=True), (503,))

    monkeypatch.setenv(
        "HC_ECOLE_CUSTOMER_ENCRYPTION_KEY",
        Fernet.generate_key().decode("ascii"),
    )
    denied(attempt(detail=True), (503,))

    monkeypatch.setenv("HC_ECOLE_CUSTOMER_ENCRYPTION_KEY", key)

    detail_response = attempt(detail=True)
    assert detail_response.status_code == 200
    assert "no-store" in detail_response.headers["Cache-Control"]
    assert detail_response.headers["Referrer-Policy"] == "same-origin"

    policies = detail_response.headers.getlist("Content-Security-Policy")
    assert any("default-src 'none'" in policy for policy in policies)
    assert any("frame-ancestors 'none'" in policy for policy in policies)

    detail_html = detail_response.get_data(as_text=True)
    assert payload()["email"] in detail_html
    assert payload()["organization"] in detail_html
    assert "1200 EUR / an" in detail_html
    assert 'data-decision="APPROVED"' in detail_html
    assert 'data-decision="REJECTED"' in detail_html
    assert key not in detail_html
    assert state() == ("REVIEW_REQUIRED", 0)

    denied(attempt(role="school"), (403,))
    denied(attempt(role="scoped"), (403,))

    denied(attempt(changes={"admin_mfa_last_verified": int(time.time()) - 601}), (403,))

    denied(
        attempt(changes={"admin_mfa_last_verified": int(time.time()) + 3600}), (403,)
    )

    denied(attempt(changes={"admin_mfa_last_verified": "invalid"}), (403,))

    denied(attempt(changes={"admin_mfa_user_id": users["school"].id}), (403,))

    denied(attempt(changes={"admin_auth_version": None}), (302, 303, 403))

    denied(attempt(changes={"admin_auth_version": 999999}), (302, 303, 403))

    denied(attempt(csrf=False), (400,))
    bearer_response = attempt(bearer=True)

    if bearer_response.status_code == 302:
        from urllib.parse import parse_qs, urlsplit

        target = urlsplit(bearer_response.headers["Location"])
        assert not target.scheme
        assert not target.netloc
        assert target.path == "/admin/login"
        assert parse_qs(target.query).get("next") == [path]

    denied(bearer_response, (302, 401, 403))

    denied(attempt(decision="SEND"), (400,))

    monkeypatch.setenv("HC_ECOLE_CUSTOMER_REVIEW", "false")
    denied(attempt(), (404,))

    monkeypatch.setenv("HC_ECOLE_CUSTOMER_REVIEW", "true")

    app.config["MFA_ENABLED"] = False
    denied(attempt(), (403,))
    app.config["MFA_ENABLED"] = True

    app.config["WTF_CSRF_ENABLED"] = False
    denied(attempt(), (503,))
    app.config["WTF_CSRF_ENABLED"] = True

    response = attempt()

    assert response.status_code == 200
    assert response.json["status"] == "APPROVED"
    assert response.json["send_authorized"] is False
    assert response.json["crm_write_authorized"] is False
    assert response.headers["Cache-Control"] == "no-store"
    assert state() == ("APPROVED", 1)

    response = attempt()
    assert response.status_code == 409
    assert state() == ("APPROVED", 1)

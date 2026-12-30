import os
from pathlib import Path

import pytest
from flask_wtf.csrf import generate_csrf

HOST = "https://ecole.helpchain.live"
ROUTE = "/api/ecole/customer-request"


@pytest.fixture
def secure_app(monkeypatch, request):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_INTAKE", "true")
    monkeypatch.setenv("MAIL_MOCK", "true")

    app = request.getfixturevalue("app")

    from backend.models import db

    with app.app_context():
        assert db.engine.url.get_backend_name() == "sqlite"
        assert (
            Path(db.engine.url.database).resolve()
            == Path(os.environ["HC_DB_PATH"]).resolve()
        )

    app.config.update(
        WTF_CSRF_ENABLED=True,
        WTF_CSRF_SSL_STRICT=True,
        MAIL_SUPPRESS_SEND=True,
    )

    assert "ecole_customer_intake.intake" in app.view_functions
    assert app.config["TESTING"] is True

    @app.get("/__customer_test_token")
    def token():
        return generate_csrf()

    request.getfixturevalue("db_schema")
    return app


@pytest.fixture
def secure_browser(secure_app):
    client = secure_app.test_client()
    response = client.get("/__customer_test_token", base_url=HOST)
    assert response.status_code == 200

    headers = {
        "Origin": HOST,
        "X-HC-Customer-Mode": "live-v1",
        "Referer": HOST + "/__customer_test_token",
        "X-CSRFToken": response.get_data(as_text=True),
    }
    return client, headers


def payload():
    return {
        "email": "director@example.invalid",
        "organization": "SYNTHETIC SCHOOL",
        "language": "fr",
        "contact_requested": True,
        "qualification": {
            "role": "director",
            "classes": "1-3",
            "start": "one_month",
            "budget": "to_discuss",
            "organisation_type": "school_france",
        },
    }


def test_integrated_preview(secure_browser):
    client, headers = secure_browser
    response = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)
    assert response.status_code == 200
    data = response.get_json()
    assert data["persisted"] is False
    assert data["preview_only"] is True
    assert data["offer"]["indicative_annual_eur"] == 1200
    assert data["send_authorized"] is False
    assert data["crm_write_authorized"] is False


def test_integrated_csrf(secure_browser):
    client, headers = secure_browser
    headers.pop("X-CSRFToken")
    assert (
        client.post(ROUTE, base_url=HOST, json=payload(), headers=headers).status_code
        == 400
    )


def test_integrated_origin(secure_browser):
    client, headers = secure_browser
    headers["Origin"] = "https://example.invalid"
    assert (
        client.post(ROUTE, base_url=HOST, json=payload(), headers=headers).status_code
        == 403
    )


def test_integrated_rate_limit(secure_browser):
    client, headers = secure_browser

    for _ in range(5):
        assert (
            client.post(
                ROUTE, base_url=HOST, json=payload(), headers=headers
            ).status_code
            == 200
        )

    assert (
        client.post(ROUTE, base_url=HOST, json=payload(), headers=headers).status_code
        == 429
    )


def test_integrated_disabled(secure_browser, monkeypatch):
    client, headers = secure_browser
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_INTAKE", "false")
    assert (
        client.post(ROUTE, base_url=HOST, json=payload(), headers=headers).status_code
        == 404
    )


@pytest.fixture
def private_queue(secure_app, monkeypatch):
    import base64
    import secrets
    from cryptography.fernet import Fernet
    from backend.extensions import db
    from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
        metadata,
    )

    monkeypatch.setenv("HC_ECOLE_CUSTOMER_PERSIST", "true")
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_PRIVACY_READY", "true")

    key = Fernet.generate_key()
    monkeypatch.setenv(
        "HC_ECOLE_CUSTOMER_ENCRYPTION_KEY",
        key.decode("ascii"),
    )
    monkeypatch.setenv(
        "HC_ECOLE_CUSTOMER_DIGEST_KEY",
        base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    )

    with secure_app.app_context():
        engine = db.engine
        assert engine.dialect.name == "sqlite"
        assert (
            Path(engine.url.database).resolve()
            == Path(os.environ["HC_DB_PATH"]).resolve()
        )
        metadata.create_all(engine)
        from backend.helpchain_backend.src.services.ecole_sales.customer_rate_limit import (
            metadata as quota_metadata,
        )

        quota_metadata.create_all(engine)

    monkeypatch.setenv(
        "HC_ECOLE_CUSTOMER_QUOTA_KEY",
        base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    )

    try:
        yield engine, key
    finally:
        quota_metadata.drop_all(engine)
        metadata.drop_all(engine)


def test_integrated_encrypted_persistence(secure_browser, private_queue):
    from sqlalchemy import select
    from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
        queue,
        read_customer_request,
    )

    client, headers = secure_browser
    engine, key = private_queue

    first = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)
    assert first.status_code == 200
    data = first.get_json()

    assert data["persisted"] is True
    assert data["preview_only"] is False
    assert data["send_authorized"] is False
    assert data["crm_write_authorized"] is False
    assert data["human_review_required"] is True
    assert "no-store" in first.headers["Cache-Control"]

    second = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)
    assert second.status_code == 200
    assert second.get_json()["request_id"] == data["request_id"]

    with engine.connect() as conn:
        row = conn.execute(select(queue)).mappings().one()
        assert payload()["email"] not in row["payload"]
        assert payload()["organization"] not in row["payload"]
        assert row["status"] == "REVIEW_REQUIRED"

    detail = read_customer_request(
        engine,
        data["request_id"],
        enabled=True,
        encryption_key=key,
    )

    assert detail["request"] == payload()
    assert detail["assessment"]["offer"]["indicative_annual_eur"] == 1200


def test_integrated_missing_keys(secure_browser, private_queue, monkeypatch):
    from sqlalchemy import select, func
    from backend.helpchain_backend.src.services.ecole_sales.customer_queue import queue

    client, headers = secure_browser
    engine, _ = private_queue

    monkeypatch.delenv("HC_ECOLE_CUSTOMER_ENCRYPTION_KEY")

    response = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)

    assert response.status_code == 503
    assert payload()["email"] not in response.get_data(as_text=True)

    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(queue)).scalar_one() == 0


def test_integrated_preview_does_not_persist(
    secure_browser, private_queue, monkeypatch
):
    from sqlalchemy import select, func
    from backend.helpchain_backend.src.services.ecole_sales.customer_queue import queue

    client, headers = secure_browser
    engine, _ = private_queue

    monkeypatch.setenv("HC_ECOLE_CUSTOMER_PERSIST", "false")

    response = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)

    assert response.status_code == 200
    assert response.get_json()["persisted"] is False

    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(queue)).scalar_one() == 0


def test_integrated_privacy_gate(secure_browser, private_queue, monkeypatch):
    from sqlalchemy import select, func
    from backend.helpchain_backend.src.services.ecole_sales.customer_queue import queue

    client, headers = secure_browser
    engine, _ = private_queue

    monkeypatch.delenv(
        "HC_ECOLE_CUSTOMER_PRIVACY_READY",
        raising=False,
    )

    response = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)

    assert response.status_code == 503
    assert "no-store" in response.headers["Cache-Control"]

    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(queue)).scalar_one() == 0


def test_integrated_missing_quota_key(secure_browser, private_queue, monkeypatch):
    from sqlalchemy import select, func
    from backend.helpchain_backend.src.services.ecole_sales.customer_queue import queue

    client, headers = secure_browser
    engine, _ = private_queue

    monkeypatch.delenv("HC_ECOLE_CUSTOMER_QUOTA_KEY")

    response = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)

    assert response.status_code == 503

    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(queue)).scalar_one() == 0


def test_integrated_persistent_quota(secure_browser, private_queue, monkeypatch):
    import base64
    from backend.helpchain_backend.src.services.ecole_sales.customer_rate_limit import (
        consume_request,
    )

    client, headers = secure_browser
    engine, _ = private_queue

    key = base64.urlsafe_b64decode(os.environ["HC_ECOLE_CUSTOMER_QUOTA_KEY"])

    for _ in range(5):
        assert consume_request(engine, "127.0.0.1", key)

    response = client.post(
        ROUTE,
        base_url=HOST,
        json=payload(),
        headers=headers,
        environ_overrides={"REMOTE_ADDR": "127.0.0.1"},
    )

    assert response.status_code == 429
    assert response.get_json()["error"] == "RATE_LIMITED"


def test_integrated_stale_preview_form(secure_browser, private_queue):
    from sqlalchemy import select, func
    from backend.helpchain_backend.src.services.ecole_sales.customer_queue import queue

    client, headers = secure_browser
    engine, _ = private_queue

    headers["X-HC-Customer-Mode"] = "preview"

    response = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)

    assert response.status_code == 409
    assert response.get_json()["error"] == "FORM_REFRESH_REQUIRED"

    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(queue)).scalar_one() == 0


@pytest.mark.parametrize("lang", ["bg", "fr", "en"])
def test_integrated_form_modes(secure_browser, private_queue, monkeypatch, lang):
    client, _ = secure_browser
    url = "/ecole/customer-request?lang=" + lang

    monkeypatch.setenv("HC_ECOLE_CUSTOMER_PERSIST", "false")

    preview = client.get(url, base_url=HOST)
    assert preview.status_code == 200
    assert 'data-mode="preview"' in preview.get_data(as_text=True)

    monkeypatch.setenv("HC_ECOLE_CUSTOMER_PERSIST", "true")

    live = client.get(url, base_url=HOST)
    assert live.status_code == 200

    body = live.get_data(as_text=True)

    assert 'data-mode="live-v1"' in body
    assert 'id="contact_requested"' in body
    assert 'href="/privacy"' in body
    assert "no-store" in live.headers["Cache-Control"]

    expected = {
        "bg": "Не въвеждайте данни за ученици.",
        "fr": "Ne saisissez aucune donnée concernant des élèves.",
        "en": "Do not enter student data.",
    }

    assert expected[lang] in body

    monkeypatch.delenv("HC_ECOLE_CUSTOMER_PRIVACY_READY")

    blocked = client.get(url, base_url=HOST)
    assert blocked.status_code == 200
    assert 'data-mode="preview"' in blocked.get_data(as_text=True)

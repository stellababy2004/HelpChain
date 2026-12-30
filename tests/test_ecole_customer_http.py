import secrets

import pytest
from flask import Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect, generate_csrf

from backend.helpchain_backend.src.routes.ecole_customer_intake import (
    register_customer_intake,
)
from backend.helpchain_backend.src.services.ecole_sales.validation import MAX_BODY

HOST = "https://ecole.helpchain.live"
ROUTE = "/api/ecole/customer-request"


@pytest.fixture
def http_app(monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_INTAKE", "true")

    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SECRET_KEY=secrets.token_hex(32),
        WTF_CSRF_ENABLED=True,
        WTF_CSRF_SSL_STRICT=True,
    )

    CSRFProtect(app)
    limiter = Limiter(
        get_remote_address,
        app=app,
        storage_uri="memory://",
    )

    @app.get("/test-token")
    def token():
        return generate_csrf()

    assert register_customer_intake(app, limiter) is True
    return app


@pytest.fixture
def browser(http_app):
    client = http_app.test_client()
    token = client.get("/test-token", base_url=HOST).get_data(as_text=True)
    headers = {
        "Origin": HOST,
        "Referer": HOST + "/test-token",
        "X-CSRFToken": token,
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


def test_valid_preview(browser):
    client, headers = browser
    response = client.post(ROUTE, base_url=HOST, json=payload(), headers=headers)
    assert response.status_code == 200
    data = response.get_json()
    assert data["preview_only"] is True
    assert data["persisted"] is False
    assert data["offer"]["indicative_annual_eur"] == 1200
    assert data["send_authorized"] is False
    assert data["crm_write_authorized"] is False
    assert response.headers["Cache-Control"] == "no-store"
    assert b"director@example.invalid" not in response.data


def test_missing_csrf(browser):
    client, headers = browser
    headers.pop("X-CSRFToken")
    assert (
        client.post(ROUTE, base_url=HOST, json=payload(), headers=headers).status_code
        == 400
    )


def test_wrong_origin(browser):
    client, headers = browser
    headers["Origin"] = "https://example.invalid"
    assert (
        client.post(ROUTE, base_url=HOST, json=payload(), headers=headers).status_code
        == 403
    )


def test_disabled(browser, monkeypatch):
    client, headers = browser
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_INTAKE", "false")
    assert (
        client.post(ROUTE, base_url=HOST, json=payload(), headers=headers).status_code
        == 404
    )


def test_wrong_content_type(browser):
    client, headers = browser
    assert (
        client.post(
            ROUTE,
            base_url=HOST,
            data="invalid",
            content_type="text/plain",
            headers=headers,
        ).status_code
        == 415
    )


def test_oversized_body(browser):
    client, headers = browser
    assert (
        client.post(
            ROUTE,
            base_url=HOST,
            data=b"x" * (MAX_BODY + 1),
            content_type="application/json",
            headers=headers,
        ).status_code
        == 413
    )


@pytest.mark.parametrize(
    "body",
    [
        '{"email":"a","email":"b"}',
        '{"value":NaN}',
        "{",
    ],
)
def test_invalid_json(browser, body):
    client, headers = browser
    assert (
        client.post(
            ROUTE,
            base_url=HOST,
            data=body,
            content_type="application/json",
            headers=headers,
        ).status_code
        == 400
    )


def test_rate_limit(browser):
    client, headers = browser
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


def test_disabled_at_registration(monkeypatch):
    monkeypatch.delenv("HC_ECOLE_CUSTOMER_INTAKE", raising=False)
    app = Flask(__name__)
    assert register_customer_intake(app, None) is False
    assert app.test_client().post(ROUTE).status_code == 404


@pytest.mark.parametrize(
    "setting,value",
    [
        ("WTF_CSRF_ENABLED", False),
        ("WTF_CSRF_METHODS", {"PUT", "PATCH", "DELETE"}),
        ("WTF_CSRF_SSL_STRICT", False),
        ("RATELIMIT_ENABLED", False),
        ("limiter.enabled", False),
    ],
)
def test_security_configuration_fails_closed(
    http_app, browser, monkeypatch, setting, value
):
    from backend.helpchain_backend.src.routes import ecole_customer_intake

    client, headers = browser

    def forbidden_processing(*args, **kwargs):
        pytest.fail("Customer processing must not run")

    monkeypatch.setattr(
        ecole_customer_intake,
        "prepare_customer_request",
        forbidden_processing,
    )

    if setting == "limiter.enabled":
        limiters = http_app.extensions["limiter"]
        assert len(limiters) == 1
        monkeypatch.setattr(next(iter(limiters)), "enabled", value)
    else:
        monkeypatch.setitem(http_app.config, setting, value)

    response = client.post(
        ROUTE,
        base_url=HOST,
        json=payload(),
        headers=headers,
    )

    assert response.status_code == 503
    assert b"director@example.invalid" not in response.data

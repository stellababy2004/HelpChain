"""Isolated synthetic BG/FR browser acceptance."""

import json
import secrets
import sys
import types
from pathlib import Path

import pytest
from flask import Blueprint, Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_wtf.csrf import CSRFProtect
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import create_engine, func, select


@pytest.mark.browser
def test_ecole_public_intake_bg_fr(monkeypatch):
    root = (
        Path(__file__).resolve().parents[1]
        / "backend/helpchain_backend/src"
    )

    for name, path in [
        ("hc_test", root),
        ("hc_test.routes", root / "routes"),
        ("hc_test.services", root / "services"),
    ]:
        module = types.ModuleType(name)
        module.__path__ = [str(path)]
        monkeypatch.setitem(sys.modules, name, module)

    from hc_test.routes.ecole_demo_preview import register_demo_preview
    from hc_test.routes.ecole_public_intake import (
        ORIGIN,
        register_public_intake,
    )
    from hc_test.services.ecole_sales.cloud_queue import metadata, queue

    for key, value in {
        "HC_ECOLE_STAGING": "1",
        "HC_ECOLE_DEMO_PREVIEW": "true",
        "HC_ECOLE_PUBLIC_INTAKE": "true",
    }.items():
        monkeypatch.setenv(key, value)

    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SECRET_KEY=secrets.token_hex(32),
        HC_ECOLE_QUOTA_SECRET=secrets.token_bytes(32),
    )

    CSRFProtect(app)
    limiter = Limiter(
        get_remote_address,
        app=app,
        storage_uri="memory://",
    )

    bp = Blueprint("preview", __name__)
    register_demo_preview(bp)
    app.register_blueprint(bp)
    assert register_public_intake(app, limiter)

    engine = create_engine("sqlite:///:memory:")
    metadata.create_all(engine)

    from hc_test.services.ecole_sales.rate_limit import (
        metadata as quota_metadata,
        consume,
    )

    quota_metadata.create_all(engine)
    app.extensions["ecole_test_queue"] = engine

    client = app.test_client()
    receipts = []
    payloads = []
    external = []
    errors = []

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page(service_workers="block")
            page.set_default_timeout(10000)
            page.on("pageerror", lambda error: errors.append(str(error)))

            def route(r):
                req = r.request

                if not req.url.startswith(ORIGIN + "/"):
                    external.append(req.url)
                    return r.abort()

                headers = {
                    k: v
                    for k, v in req.all_headers().items()
                    if k not in ("cookie", "host", "content-length")
                }

                response = client.open(
                    req.url[len(ORIGIN):],
                    base_url=ORIGIN,
                    method=req.method,
                    headers=headers,
                    data=req.post_data_buffer,
                )

                if req.url.endswith("/api/ecole/public-test"):
                    receipts.append(
                        (response.status_code, response.get_json(silent=True))
                    )
                    payloads.append((req.post_data_buffer, headers))

                r.fulfill(
                    status=response.status_code,
                    headers=dict(response.headers),
                    body=response.data,
                )

            page.route("**/*", route)

            for lang in ("bg", "fr"):
                page.goto(ORIGIN + "/demo-ecole-preview")
                page.locator("#" + lang).click()

                for button in (
                    "start", "publish", "parent", "open", "summary"
                ):
                    page.locator("#" + button).click()

                for i in range(5):
                    field = page.locator("#answer" + str(i))
                    options = field.locator("option").evaluate_all(
                        "(xs) => xs.map(x => x.value).filter(x => x !== '')"
                    )
                    if options:
                        field.select_option(options[0])

                page.locator("#consent").check()
                page.locator("#prepareRequest").click()
                expect(page.locator("#cloudSubmit")).to_be_enabled()

                before = len(receipts)

                with page.expect_response(
                    lambda r: r.url.endswith("/api/ecole/public-test")
                ) as response_info:
                    page.locator("#cloudSubmit").click()

                assert response_info.value.status == 200

                expected = (
                    "\u041f\u0440\u0438\u0435\u0442\u0430 "
                    "\u0442\u0435\u0441\u0442\u043e\u0432\u0430 "
                    "\u0437\u0430\u044f\u0432\u043a\u0430"
                    if lang == "bg"
                    else "Demande de test accept\u00e9e"
                )

                expect(page.locator("#cloudSubmit")).to_have_text(expected)
                expect(page.locator("#cloudSubmit")).to_be_disabled()

                assert len(receipts) == before + 1
                status, result = receipts[-1]

                assert status == 200
                assert result["accepted"] is True
                assert result["created"] is True
                assert result["synthetic"] is True
                assert result["human_review_required"] is True
                assert result["send_authorized"] is False

                payload = json.loads(payloads[-1][0])
                assert payload["language"] == lang
                assert payload["synthetic"] is True
                assert payload["contact_authorized"] is False
                assert payload["crm_write_authorized"] is False
                assert payload["send_authorized"] is False
                assert payload["calendar_write_authorized"] is False

                print("PASS:", lang.upper(), "browser acceptance")

            for raw, headers in payloads:
                response = client.post(
                    "/api/ecole/public-test",
                    base_url=ORIGIN,
                    headers=headers,
                    data=raw,
                )
                assert response.status_code == 200
                assert response.get_json()["created"] is False

            with engine.connect() as conn:
                count = conn.execute(
                    select(func.count()).select_from(queue)
                ).scalar_one()

            assert count == 2

            monkeypatch.setenv("HC_ECOLE_PUBLIC_INTAKE", "false")
            page.goto(ORIGIN + "/demo-ecole-preview")

            assert page.locator(
                'meta[name="ecole-test-csrf"]'
            ).count() == 0

            assert not external
            assert not errors

            monkeypatch.setenv("HC_ECOLE_PUBLIC_INTAKE", "true")
            client.get("/demo-ecole-preview", base_url=ORIGIN)
            raw, headers = payloads[0]

            saved_secret = app.config.pop(
                "HC_ECOLE_QUOTA_SECRET"
            )

            response = client.post(
                "/api/ecole/public-test",
                base_url=ORIGIN,
                headers=headers,
                data=raw,
                environ_overrides={"REMOTE_ADDR": "192.0.2.99"},
            )
            assert response.status_code == 503
            print("PASS: Missing HMAC secret fails closed")

            app.config["HC_ECOLE_QUOTA_SECRET"] = saved_secret

            quota_metadata.drop_all(engine)

            response = client.post(
                "/api/ecole/public-test",
                base_url=ORIGIN,
                headers=headers,
                data=raw,
                environ_overrides={"REMOTE_ADDR": "192.0.2.100"},
            )
            assert response.status_code == 503
            print("PASS: Missing quota table fails closed")

            quota_metadata.create_all(engine)

            import time
            now = int(time.time())

            for _ in range(100):
                assert consume(engine, "global", now // 86400, 100)

            response = client.post(
                "/api/ecole/public-test",
                base_url=ORIGIN,
                headers=headers,
                data=raw,
                environ_overrides={"REMOTE_ADDR": "192.0.2.101"},
            )
            assert response.status_code == 429
            print("PASS: SQL global quota enforced")

            browser.close()

    finally:
        engine.dispose()

    print("PASS: FULL LOCAL BROWSER REGRESSION")

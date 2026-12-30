import time
from datetime import timedelta

import pytest
from playwright.sync_api import expect, sync_playwright
from sqlalchemy import select, func

from backend.models import utc_now
from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    queue,
    review_audit,
)
from tests.test_ecole_customer_review_security import review_env, HOST
from tests.test_ecole_customer_queue import payload


@pytest.mark.browser
@pytest.mark.parametrize("decision", ["APPROVED", "REJECTED"])
def test_review_browser(review_env, decision):
    app, users, engine, rid = review_env
    assert engine.dialect.name == "sqlite"

    user = users["global"]
    client = app.test_client()

    with client.session_transaction(base_url=HOST) as sess:
        sess.update(
            {
                "_user_id": str(user.id),
                "_fresh": True,
                "user_id": user.id,
                "admin_id": user.id,
                "admin_user_id": user.id,
                "role": user.role,
                "is_authenticated": True,
                "is_admin": True,
                "admin_logged_in": True,
                "mfa_required": True,
                "mfa_ok_until": (utc_now() + timedelta(minutes=30)).isoformat(),
                "admin_auth_version": int(user.auth_version or 1),
                "admin_mfa_last_verified": int(time.time()),
                "admin_mfa_user_id": user.id,
            }
        )
        sess[app.config.get("MFA_SESSION_KEY", "mfa_ok")] = True

    detail = f"/admin/ecole/customer-requests/{rid}"
    review = detail + "/review"

    allowed_get = {
        detail,
        "/static/css/pages/ecole-sales-private.css",
        "/static/js/ecole_customer_review.js",
    }

    receipts = []
    errors = []
    unexpected = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge" if __import__("sys").platform == "win32" else None,
            headless=True,
        )
        try:
            page = browser.new_page(
                viewport={"width": 390, "height": 900},
                service_workers="block",
            )
            page.set_default_timeout(10000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda dialog: dialog.accept())

            def intercept(route):
                req = route.request

                if not req.url.startswith(HOST + "/"):
                    unexpected.append("external request")
                    route.abort()
                    return

                path = req.url[len(HOST) :]

                if not (
                    (req.method == "GET" and path in allowed_get)
                    or (req.method == "POST" and path == review)
                ):
                    unexpected.append(path)
                    route.abort()
                    return

                headers = {
                    k: v
                    for k, v in req.all_headers().items()
                    if k not in ("cookie", "host", "content-length")
                }

                with app.app_context():
                    response = client.open(
                        path,
                        base_url=HOST,
                        method=req.method,
                        headers=headers,
                        data=req.post_data_buffer,
                    )

                if path == review:
                    print("Referer present:", bool(headers.get("referer")))
                    print("CSRF header present:", bool(headers.get("x-csrftoken")))
                    print("HTTP status:", response.status_code)
                    body = response.get_data(as_text=True).lower()
                    for reason in (
                        "referrer header is missing",
                        "referrer does not match",
                        "csrf token is missing",
                        "csrf session token is missing",
                        "csrf tokens do not match",
                    ):
                        if reason in body:
                            print("CSRF diagnostic:", reason)

                    receipts.append(
                        (
                            response.status_code,
                            response.get_json(silent=True),
                        )
                    )

                out = dict(response.headers)
                policies = response.headers.getlist("Content-Security-Policy")
                if policies:
                    out["Content-Security-Policy"] = ", ".join(policies)

                route.fulfill(
                    status=response.status_code,
                    headers=out,
                    body=response.data,
                )

            page.route("**/*", intercept)

            response = page.goto(HOST + detail)
            assert response.status == 200

            expect(page.locator("main")).to_contain_text(payload()["email"])
            expect(page.locator(".price")).to_contain_text("1200 EUR / an")

            button = page.locator(f'button[data-decision="{decision}"]')
            expect(button).to_be_enabled()

            try:
                with page.expect_navigation():
                    button.click()
            except Exception:
                print(
                    "HTTP receipts:",
                    [(status, data is not None) for status, data in receipts],
                )
                print("Browser errors:", errors)
                print("Unexpected requests:", unexpected)
                result = page.locator("#review-result")
                if result.count():
                    print("Review result:", result.inner_text())
                raise

            expect(page.locator(".status")).to_have_text(decision)
            expect(page.locator("#customer-review")).to_have_count(0)

            assert len(receipts) == 1
            status, data = receipts[0]
            assert status == 200
            assert data["request_id"] == rid
            assert data["status"] == decision
            assert data["send_authorized"] is False
            assert data["crm_write_authorized"] is False

            with engine.connect() as conn:
                assert (
                    conn.execute(
                        select(queue.c.status).where(queue.c.request_id == rid)
                    ).scalar_one()
                    == decision
                )

                assert (
                    conn.execute(
                        select(func.count()).select_from(review_audit)
                    ).scalar_one()
                    == 1
                )

            assert not errors, errors
            assert not unexpected, unexpected
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

            print("PASS: Browser review", decision)

        finally:
            browser.close()

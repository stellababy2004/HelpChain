import pytest
from playwright.sync_api import expect, sync_playwright

from tests.test_ecole_customer_integration import secure_app, private_queue
from sqlalchemy import select, func
from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    queue,
    read_customer_request,
)

HOST = "https://ecole.helpchain.live"
ROUTE = "/ecole/customer-request"
API = "/api/ecole/customer-request"


@pytest.mark.browser
@pytest.mark.parametrize(
    "lang,width,price",
    [
        ("bg", 390, "1200 EUR"),
        ("fr", 1280, "1 200 EUR"),
        ("en", 390, "EUR 1,200"),
    ],
)
@pytest.mark.parametrize("live", [False, True])
def test_customer_browser(
    secure_app, private_queue, lang, width, price, tmp_path, monkeypatch, live
):
    engine, key = private_queue

    monkeypatch.setenv(
        "HC_ECOLE_CUSTOMER_PERSIST",
        "true" if live else "false",
    )
    monkeypatch.setenv("HC_ECOLE_PUBLIC_DEMO", "true")
    client = secure_app.test_client()
    errors = []
    unexpected = []
    receipts = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge" if __import__("sys").platform == "win32" else None,
            headless=True,
        )
        try:
            page = browser.new_page(
                viewport={"width": width, "height": 900},
                service_workers="block",
            )
            page.set_default_timeout(10000)
            page.on("pageerror", lambda e: errors.append(str(e)))

            def intercept(route):
                req = route.request

                if not req.url.startswith(HOST + "/"):
                    unexpected.append(req.url)
                    route.abort()
                    return

                path = req.url[len(HOST) :]

                if req.method != "GET" and not (req.method == "POST" and path == API):
                    unexpected.append(path)
                    route.abort()
                    return

                headers = {
                    k: v
                    for k, v in req.all_headers().items()
                    if k not in ("cookie", "host", "content-length")
                }

                response = client.open(
                    path,
                    base_url=HOST,
                    method=req.method,
                    headers=headers,
                    data=req.post_data_buffer,
                )

                if path == API:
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
            if lang in ("bg", "fr"):
                response = page.goto(HOST + "/?lang=" + lang)
                assert response.status == 200
                offer = page.locator(".customer-offer")
                expect(offer).to_be_visible()
                expect(offer).to_have_attribute("href", ROUTE + "?lang=" + lang)
                with page.expect_navigation() as navigation:
                    offer.click()
                response = navigation.value
            else:
                response = page.goto(HOST + ROUTE + "?lang=" + lang)
            assert response.status == 200
            expect(page.locator("html")).to_have_attribute("lang", lang)
            expect(page.locator("#submit")).to_be_enabled()
            expect(page.locator("#customer-form")).to_have_attribute(
                "data-mode", "live-v1" if live else "preview"
            )

            page.locator("#organization").fill("SYNTHETIC SCHOOL")
            page.locator("#email").fill("director@example.invalid")
            page.locator("#role").select_option("director")
            page.locator("#organisation_type").select_option("school_france")
            page.locator("#classes").select_option("1-3")
            page.locator("#start").select_option("one_month")
            page.locator("#budget").select_option("to_discuss")
            page.locator("#contact_requested").check()
            page.locator("#submit").click()

            expect(page.locator("#result")).to_contain_text(price)

            assert len(receipts) == 1
            status, data = receipts[0]
            assert status == 200
            assert data["persisted"] is live
            assert data["preview_only"] is not live

            with engine.connect() as conn:
                count = conn.execute(
                    select(func.count()).select_from(queue)
                ).scalar_one()

                assert count == int(live)

                if live:
                    row = conn.execute(select(queue)).mappings().one()

                    assert row["status"] == "REVIEW_REQUIRED"
                    assert "director@example.invalid" not in row["payload"]
                    assert "SYNTHETIC SCHOOL" not in row["payload"]

            if live:
                detail = read_customer_request(
                    engine,
                    data["request_id"],
                    enabled=True,
                    encryption_key=key,
                )

                assert detail["request"]["language"] == lang
                assert detail["request"]["email"] == "director@example.invalid"
                assert detail["assessment"]["offer"]["indicative_annual_eur"] == 1200

                received = {
                    "bg": "Заявката е запазена за преглед.",
                    "fr": "Demande enregistrée pour examen.",
                    "en": "Request stored for review.",
                }

                expect(page.locator("#result")).to_contain_text(received[lang])
            assert data["send_authorized"] is False
            assert data["crm_write_authorized"] is False
            assert data["human_review_required"] is True

            assert not errors, errors
            assert not unexpected, unexpected

            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

            mode = "live" if live else "preview"
            screenshot = tmp_path / ("customer-" + lang + "-" + mode + ".png")
            page.screenshot(path=str(screenshot), full_page=True)

            print("PASS: Browser E2E", lang.upper(), screenshot)

        finally:
            browser.close()

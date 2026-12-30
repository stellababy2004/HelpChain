from urllib.parse import urlsplit

import pytest
from playwright.sync_api import sync_playwright

PUBLIC = "https://ecole.helpchain.live"


@pytest.mark.browser
def test_public_demo_browser(client, monkeypatch, tmp_path):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    monkeypatch.setenv("HC_ECOLE_PUBLIC_DEMO", "true")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge" if __import__("sys").platform == "win32" else None,
            headless=True,
        )
        try:
            for lang, width in (("bg", 390), ("fr", 1280)):
                page = browser.new_page(viewport={"width": width, "height": 900})
                unexpected = []
                errors = []
                page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))

                def serve(route, unexpected=unexpected):
                    req = route.request
                    url = urlsplit(req.url)

                    if url.netloc != urlsplit(PUBLIC).netloc or req.method != "GET":
                        unexpected.append(req.method)
                        route.abort()
                        return

                    if url.path == "/api/ecole/public-test":
                        unexpected.append(url.path)
                        route.abort()
                        return

                    path = url.path + ("?" + url.query if url.query else "")
                    res = client.get(path, base_url=PUBLIC)
                    headers = dict(res.headers)

                    policies = res.headers.getlist("Content-Security-Policy")
                    if policies:
                        headers["Content-Security-Policy"] = ", ".join(policies)

                    headers.pop("Content-Length", None)
                    route.fulfill(
                        status=res.status_code,
                        headers=headers,
                        body=res.data,
                    )

                page.route("**/*", serve)
                page.goto(PUBLIC + "/?lang=" + lang)
                card = page.locator(".card.director")
                assert card.is_visible()
                card.locator("a").click()

                assert page.url == PUBLIC + "/demo-ecole"
                page.locator("#" + lang).click()
                page.locator("#start").click()
                page.locator("#publish").click()
                page.locator("#parent").click()
                page.locator("#open").click()
                page.locator("#summary").click()

                assert page.locator(".proposal").is_visible()
                assert page.locator("#cloudSubmit").count() == 0
                assert page.locator('meta[name="ecole-test-csrf"]').count() == 0

                blocked = page.evaluate("""
                    async () => {
                        try {
                            await fetch("/api/ecole/public-test");
                            return false;
                        } catch {
                            return true;
                        }
                    }
                """)

                assert blocked
                assert not unexpected
                assert not errors
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )

                page.screenshot(
                    path=str(tmp_path / ("public-demo-" + lang + ".png")),
                    full_page=True,
                )
                print("PASS: Browser E2E " + lang.upper())
                page.close()
        finally:
            browser.close()

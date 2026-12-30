"""Isolated landing-page and browser acceptance."""

STAGE = "https://helpchain-ecole-staging.onrender.com"
PUBLIC = "https://ecole.helpchain.live"


def test_director_card_gate(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.delenv("HC_ECOLE_DEMO_PREVIEW", raising=False)
    assert b"school-director-title" not in client.get("/", base_url=STAGE).data
    monkeypatch.setenv("HC_ECOLE_DEMO_PREVIEW", "true")
    for lang in ("bg", "fr", "en"):
        response = client.get("/?lang=" + lang, base_url=STAGE)
        assert response.status_code == 200
        assert b'id="school-director-title"' in response.data
        assert b'href="/demo-ecole-preview"' in response.data
    assert b"school-director-title" not in client.get("/", base_url=PUBLIC).data
    assert (
        b"school-director-title"
        not in client.get("/", base_url=STAGE.replace("https:", "http:")).data
    )


def test_director_card_browser(client, monkeypatch, tmp_path):
    from urllib.parse import urlsplit
    from playwright.sync_api import sync_playwright

    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.setenv("HC_ECOLE_DEMO_PREVIEW", "true")
    monkeypatch.delenv("HC_ECOLE_PUBLIC_INTAKE", raising=False)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        try:
            for width in (390, 1280):
                page = browser.new_page(viewport={"width": width, "height": 900})

                def serve(route):
                    url = urlsplit(route.request.url)
                    if (
                        url.netloc != urlsplit(STAGE).netloc
                        or route.request.method != "GET"
                    ):
                        route.abort()
                        return
                    response = client.get(
                        url.path + ("?" + url.query if url.query else ""),
                        base_url=STAGE,
                    )
                    route.fulfill(
                        status=response.status_code,
                        content_type=response.content_type,
                        body=response.data,
                    )

                page.route("**/*", serve)
                page.goto(STAGE + "/?lang=fr")
                card = page.locator(".card.director")
                assert card.is_visible()
                assert card.locator("h2").inner_text() == "Vous dirigez une école ?"
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                page.screenshot(
                    path=str(tmp_path / f"director-{width}.png"), full_page=True
                )
                card.locator("a").click()
                assert page.url == STAGE + "/demo-ecole-preview"
                assert page.locator("#screen").is_visible()
                page.close()
        finally:
            browser.close()

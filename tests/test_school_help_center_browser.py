import os


def test_school_help_center_browser(client, monkeypatch, tmp_path):
    from playwright.sync_api import sync_playwright

    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    # Keep the Linux Edge Unix socket path below the OS limit.
    if os.name == "posix":
        monkeypatch.setenv("TMPDIR", "/tmp")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        try:
            for width in (390, 1280):
                page = browser.new_page(viewport={"width": width, "height": 900})

                def serve(route):
                    from urllib.parse import urlsplit

                    url = urlsplit(route.request.url)
                    response = client.get(
                        url.path + ("?" + url.query if url.query else ""),
                        base_url="https://ecole.helpchain.live",
                    )
                    route.fulfill(
                        status=response.status_code,
                        content_type=response.content_type,
                        body=response.data,
                    )

                page.route("https://ecole.helpchain.live/**", serve)
                page.goto("https://ecole.helpchain.live/help?lang=bg")
                assert page.locator("summary").count() == 8
                page.locator("summary").first.click()
                assert page.locator("details[open] p").first.is_visible()
                assert page.evaluate(
                    "document.documentElement.scrollWidth <= innerWidth"
                )
                page.screenshot(
                    path=str(tmp_path / f"help-bg-{width}.png"), full_page=True
                )
                page.locator('a[lang="fr"]').click()
                assert page.locator("html").get_attribute("lang") == "fr"
                assert page.locator("summary").count() == 8
                for lang in ("bg", "fr"):
                    page.goto(f"https://ecole.helpchain.live/help?lang={lang}")
                    assert page.locator(".help-shot img").count() == 8
                    for index in range(8):
                        details = page.locator("details").nth(index)
                        details.locator("summary").click()
                        img = details.locator(".help-shot img")
                        img.scroll_into_view_if_needed()
                        assert img.evaluate(
                            "(img) => img.decode().then(() => img.naturalWidth > 0)"
                        )
                        assert img.get_attribute("src").endswith(f"-{lang}.webp")
                        assert img.get_attribute("alt")
                        assert details.locator(".help-shot a").get_attribute(
                            "href"
                        ) == img.get_attribute("src")
                        assert page.evaluate(
                            "document.documentElement.scrollWidth <= innerWidth"
                        )
                        details.locator("summary").click()
                page.close()
        finally:
            browser.close()

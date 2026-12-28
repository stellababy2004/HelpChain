from pathlib import Path

import pytest
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.browser
@pytest.mark.parametrize("width", [393, 1440])
def test_audio_toolbar_position(width):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(
                viewport={"width": width, "height": 852},
                offline=True,
            )
            page.set_content("""
                <body class="hc-page-home" data-hc-page="/">
                    <button id="hcA11yBtn">Accessibility</button>
                    <aside class="hc-a11y-drawer"></aside>
                    <main>Sample text</main>
                    <div id="hcA11ySelectionAudioToolbar"
                         class="hc-a11y-selection-audio">
                        <button>Play</button>
                        <button>Stop</button>
                    </div>
                </body>
            """)
            for path in (
                "static/css/styles.css",
                "static/css/pages/public-v3.css",
            ):
                page.add_style_tag(
                    content=(ROOT / path).read_text(encoding="utf-8")
                )

            toolbar = page.locator("#hcA11ySelectionAudioToolbar")
            assert toolbar.evaluate(
                "el => getComputedStyle(el).position"
            ) == "fixed"
            assert toolbar.evaluate(
                "el => getComputedStyle(el).zIndex"
            ) == "1200"
            assert toolbar.is_visible()

            toolbar.evaluate("el => el.hidden = true")
            assert not toolbar.is_visible()
        finally:
            browser.close()
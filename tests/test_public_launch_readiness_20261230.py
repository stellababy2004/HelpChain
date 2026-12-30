from bs4 import BeautifulSoup
import pytest


@pytest.mark.parametrize(
    "locale, founder, pilot",
    [
        (
            "fr",
            "Stella Stoyanova",
            "Les pilotes de coordination sociale sont en pr\u00e9paration",
        ),
        ("en", "Stella Stoyanova", "Social coordination pilots are being prepared"),
        (
            "bg",
            "\u0421\u0442\u0435\u043b\u0430 \u0421\u0442\u043e\u044f\u043d\u043e\u0432\u0430",
            "\u041f\u0438\u043b\u043e\u0442\u0438\u0442\u0435 \u0437\u0430 \u0441\u043e\u0446\u0438\u0430\u043b\u043d\u0430 \u043a\u043e\u043e\u0440\u0434\u0438\u043d\u0430\u0446\u0438\u044f \u0441\u0435 \u043f\u043e\u0434\u0433\u043e\u0442\u0432\u044f\u0442",
        ),
    ],
)
def test_public_launch_readiness(app, locale, founder, pilot):
    with app.test_client() as client:
        with client.session_transaction() as session:
            session["lang"] = locale
        home = client.get("/")
        about = client.get("/about")
        assert home.status_code == about.status_code == 200
        assert home.headers["Content-Language"] == locale
        h = BeautifulSoup(home.data, "html.parser")
        a = BeautifulSoup(about.data, "html.parser")
        assert not h.select(".hc-home-premium__hero-public-cta")
        images = h.select(f'img[src*="helpchain-public-demo-workspace-{locale}.png"]')
        assert len(images) == 2
        asset = client.get(images[0]["src"])
        assert asset.status_code == 200
        assert asset.data.startswith(b"\x89PNG\r\n\x1a\n")
        assert h.select_one("#hcA11yTabAudio")
        assert h.select_one("#hcA11yPaneAudio")
        for blocked in (
            "#hcA11yTabMotor",
            "#hcA11yPaneMotor",
            "#hcA11yTabMore",
            "#hcA11yPaneMore",
            "#hcA11yVoiceGuidance",
            "#hcA11yAutoRead",
        ):
            assert not h.select(blocked)
        for tab in h.select(".hc-a11y-tab[aria-controls]"):
            assert h.find(id=tab["aria-controls"]), tab["id"]
        assert "Stella Stoyanova" in a.select_one(
            '[aria-labelledby="about-founder"]'
        ).get_text(" ", strip=True)
        portrait = a.select_one(".hc-about__founder-photo img")
        assert portrait["alt"] and portrait["width"] == portrait["height"]
        photo = client.get(portrait["src"])
        assert (
            photo.status_code == 200
            and photo.data[:4] == b"RIFF"
            and photo.data[8:12] == b"WEBP"
        )
        assert a.select_one(".hc-about__founder-quote")
        portfolio = a.select_one(
            '.hc-about__founder-copy a[href="https://stellabarbarella.com"]'
        )
        assert portfolio["target"] == "_blank"
        assert {"noopener", "noreferrer"} <= set(portfolio["rel"])
        assert pilot in a.select_one('[aria-labelledby="about-pilot"]').get_text(
            " ", strip=True
        )
        assert a.select_one('[data-hc-event="about_closing_cta"]')["href"] == "/demo"
        assert client.get("/demo").status_code == 200

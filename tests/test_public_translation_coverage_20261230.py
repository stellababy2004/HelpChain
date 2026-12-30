from pathlib import Path
from babel.messages.extract import extract_from_file
from babel.messages.pofile import read_po
from bs4 import BeautifulSoup
import pytest

ROOT = Path(__file__).resolve().parents[1]
PAGES = (
    "terms",
    "contact",
    "base",
    "legal",
    "privacy",
    "home_new_slim",
    "about",
    "securite",
    "architecture",
    "architecture_redesign",
    "cas_usage",
    "comment_ca_marche",
    "deploiement",
    "faq",
    "gouvernance",
    "offre",
    "pilotage_indicateurs",
    "professionnels_pilote",
    "professionnels_pilote_thanks",
)


@pytest.mark.parametrize("locale", ("bg", "en"))
@pytest.mark.parametrize("page", PAGES)
def test_public_template_messages_translated(locale, page):
    with (ROOT / "translations" / locale / "LC_MESSAGES/messages.po").open("rb") as f:
        catalog = read_po(f, locale=locale)
    messages = {
        m
        for _, m, _, _ in extract_from_file(
            "jinja2",
            str(ROOT / "templates" / (page + ".html")),
            keywords={"_": None, "gettext": None, "ngettext": (1, 2)},
            options={"encoding": "utf-8"},
        )
        if isinstance(m, str)
    }
    missing = [
        m
        for m in messages
        if not catalog.get(m) or not catalog.get(m).string or catalog.get(m).fuzzy
    ]
    assert not missing, (locale, page, missing)


@pytest.mark.parametrize(
    "locale, contact, emergency, footer",
    [
        (
            "bg",
            "Подгответе вашата заявка",
            "HelpChain не е спешна служба.",
            "Контакти и сътрудничество",
        ),
        (
            "en",
            "Prepare your request",
            "HelpChain is not an emergency service.",
            "Contact & cooperation",
        ),
    ],
)
def test_reported_french_fallbacks_removed(app, locale, contact, emergency, footer):
    with app.test_client() as client:
        with client.session_transaction() as session:
            session["lang"] = locale
        for route, expected, forbidden in [
            ("/contact", contact, "Préparer votre demande"),
            (
                "/conditions_utilisation",
                emergency,
                "HelpChain n’est pas un service d’urgence.",
            ),
            ("/securite", footer, "Contact & coopération"),
        ]:
            response = client.get(route)
            assert (
                response.status_code == 200
                and response.headers["Content-Language"] == locale
            )
            rendered = BeautifulSoup(response.data, "html.parser").get_text(
                " ", strip=True
            )
            assert expected in rendered
            assert forbidden not in rendered

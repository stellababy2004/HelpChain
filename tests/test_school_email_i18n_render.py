from pathlib import Path
import subprocess
import sys

import pytest
from flask import render_template
from flask_babel import force_locale


@pytest.fixture(scope="module", autouse=True)
def compile_school_catalogs():
    root = Path(__file__).resolve().parents[1]
    for locale in ("bg", "fr", "en"):
        subprocess.run(
            [sys.executable, "-m", "babel.messages.frontend", "compile", "-d", "translations", "-l", locale],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
        )


def test_parent_magic_link_emails_preserve_language_and_expiry(app):
    link = "https://ecole.example.invalid/parents/access/test-token"
    with app.test_request_context("/parents/?lang=bg"), force_locale("bg"):
        bg = render_template("emails/parent_magic_link_bg.html", parent_link=link)
    with app.test_request_context("/parents/?lang=fr"), force_locale("fr"):
        fr = render_template("emails/parent_magic_link_fr.html", parent_link=link)
    assert "Здравейте" in bg
    assert "Към портала за родители" in bg
    assert "24 часа" in bg
    assert "Bonjour" in fr
    assert "Accéder au portail parents" in fr
    assert "24 heures" in fr
    assert link in bg and link in fr


def test_teacher_magic_link_preserves_bilingual_content_and_expiry(app):
    with app.test_request_context("/teachers/"), force_locale("bg"):
        html = render_template(
            "emails/school_teacher_magic_link.html",
            teacher_name="Example Teacher",
            teacher_link="https://ecole.example.invalid/teachers/access/test-token",
        )
    assert "Здравейте" in html
    assert "Bonjour" in html
    assert "15 минути" in html
    assert "15 minutes" in html
    assert "https://ecole.example.invalid/teachers/access/test-token" in html

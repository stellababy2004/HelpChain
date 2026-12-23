"""Staging-only, offline synthetic preview. No intake, DB, Notion or mail calls."""

import os
from pathlib import Path

from flask import abort, current_app, request, send_from_directory
from flask_wtf.csrf import generate_csrf
from markupsafe import escape

ASSETS = Path(__file__).with_name("ecole_demo_preview_assets")
STAGING_HOST = "helpchain-ecole-staging.onrender.com"


def demo_preview_available():
    return (
        os.environ.get("HC_ECOLE_STAGING") == "1"
        and os.environ.get("HC_ECOLE_DEMO_PREVIEW") == "true"
        and request.host.lower() == STAGING_HOST
        and request.is_secure
    )


def preview(filename="demo.html"):
    if not demo_preview_available() or filename not in {"demo.html", "demo.js"}:
        abort(404)
    response = send_from_directory(ASSETS, filename)
    if (
        filename == "demo.html"
        and os.environ.get("HC_ECOLE_PUBLIC_INTAKE") == "true"
        and "ecole_public_intake.intake" in current_app.view_functions
        and current_app.extensions.get("ecole_test_queue") is not None
    ):
        html = (ASSETS / filename).read_text(encoding="utf-8")
        html = html.replace("connect-src 'none'", "connect-src 'self'")
        html = html.replace(
            "</head>",
            '<meta name="ecole-test-csrf" content="'
            + str(escape(generate_csrf()))
            + '"></head>',
        )
        response = current_app.response_class(html, mimetype="text/html")
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


PUBLIC_HOST = "ecole.helpchain.live"


def public_demo_available():
    return (
        os.environ.get("SCHOOL_PILOT_MODE") == "true"
        and os.environ.get("HC_ECOLE_PUBLIC_DEMO") == "true"
        and request.host.lower() == PUBLIC_HOST
        and request.is_secure
    )


def public_demo(filename="demo.html"):
    if not public_demo_available() or filename not in {"demo.html", "demo.js"}:
        abort(404)

    if filename == "demo.html":
        html = (ASSETS / filename).read_text(encoding="utf-8")
        html = html.replace(
            "/demo-ecole-preview/demo.js",
            "/demo-ecole/demo.js",
        )
        response = current_app.response_class(html, mimetype="text/html")
    else:
        response = send_from_directory(ASSETS, filename)

    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = (
        "default-src 'none'; script-src 'self'; "
        "style-src 'unsafe-inline'; img-src data:; "
        "connect-src 'none'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    )
    return response


def register_demo_preview(bp):
    bp.add_url_rule("/demo-ecole", "ecole_public_demo", public_demo, methods=["GET"])
    bp.add_url_rule(
        "/demo-ecole/<filename>",
        "ecole_public_demo_asset",
        public_demo,
        methods=["GET"],
    )
    bp.add_url_rule(
        "/demo-ecole-preview", "ecole_demo_preview", preview, methods=["GET"]
    )
    bp.add_url_rule(
        "/demo-ecole-preview/<filename>",
        "ecole_demo_preview_asset",
        preview,
        methods=["GET"],
    )

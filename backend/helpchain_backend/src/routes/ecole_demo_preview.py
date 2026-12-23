"""Staging-only, offline synthetic preview. No intake, DB, Notion or mail calls."""

import os
from pathlib import Path

from flask import abort, current_app, request, send_from_directory
from flask_wtf.csrf import generate_csrf
from markupsafe import escape

ASSETS = Path(__file__).with_name("ecole_demo_preview_assets")
STAGING_HOST = "helpchain-ecole-staging.onrender.com"


def preview(filename="demo.html"):
    if (
        os.environ.get("HC_ECOLE_STAGING") != "1"
        or os.environ.get("HC_ECOLE_DEMO_PREVIEW") != "true"
        or request.host.lower() != STAGING_HOST
        or not request.is_secure
        or filename not in {"demo.html", "demo.js"}
    ):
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


def register_demo_preview(bp):
    bp.add_url_rule(
        "/demo-ecole-preview", "ecole_demo_preview", preview, methods=["GET"]
    )
    bp.add_url_rule(
        "/demo-ecole-preview/<filename>",
        "ecole_demo_preview_asset",
        preview,
        methods=["GET"],
    )

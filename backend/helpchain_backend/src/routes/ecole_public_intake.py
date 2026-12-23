"""Disabled-by-default synthetic staging intake."""

import os

from flask import Blueprint, abort, current_app, jsonify, request
from flask_limiter import Limiter
from flask_wtf.csrf import CSRFProtect
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.exceptions import BadRequest, ServiceUnavailable

from ..services.ecole_sales.cloud_queue import enqueue
from ..services.ecole_sales.rate_limit import consume_request
from ..services.ecole_sales.validation import MAX_BODY

HOST = "helpchain-ecole-staging.onrender.com"
ORIGIN = "https://" + HOST


def register_public_intake(app, limiter):
    if os.environ.get("HC_ECOLE_STAGING") != "1":
        return False

    if os.environ.get("HC_ECOLE_PUBLIC_INTAKE") != "true":
        return False

    if not isinstance(limiter, Limiter):
        raise RuntimeError("Real rate limiter required")

    if limiter not in app.extensions.get("limiter", set()):
        raise RuntimeError("Initialized rate limiter required")

    csrf = app.extensions.get("csrf")

    if not isinstance(csrf, CSRFProtect):
        raise RuntimeError("CSRF protection required")

    bp = Blueprint("ecole_public_intake", __name__)

    @bp.post("/api/ecole/public-test")
    @limiter.limit("5 per minute")
    @limiter.shared_limit(
        "100 per day", scope="ecole_synthetic_global", key_func=lambda: "global"
    )
    def intake():
        if os.environ.get("HC_ECOLE_STAGING") != "1":
            abort(404)

        if os.environ.get("HC_ECOLE_PUBLIC_INTAKE") != "true":
            abort(404)

        if request.host.lower() != HOST or not request.is_secure:
            abort(404)

        if request.headers.get("Origin") != ORIGIN:
            abort(403)

        csrf.protect()

        if request.mimetype != "application/json":
            abort(415)

        length = request.content_length

        if length is None or length <= 0 or length > MAX_BODY:
            abort(413)

        engine = current_app.extensions.get("ecole_test_queue")

        if engine is None:
            abort(503)

        # Initial local acceptance only.
        # External databases remain explicitly blocked.
        if engine.url.drivername != "sqlite":
            abort(503)

        if engine.url.database != ":memory:":
            abort(503)

        secret = current_app.config.get("HC_ECOLE_QUOTA_SECRET")

        if not isinstance(secret, bytes) or len(secret) < 32:
            abort(503)

        if not request.remote_addr:
            abort(503)

        try:
            if not consume_request(engine, request.remote_addr, secret):
                abort(429)
        except (SQLAlchemyError, ValueError):
            abort(503)

        raw = request.stream.read(MAX_BODY + 1)

        if len(raw) > MAX_BODY:
            abort(413)

        try:
            result = enqueue(engine, raw, enabled=True)
        except ValueError as exc:
            raise BadRequest() from exc
        except SQLAlchemyError as exc:
            raise ServiceUnavailable() from exc

        response = jsonify(
            accepted=True,
            created=result["created"],
            synthetic=True,
            human_review_required=True,
            send_authorized=False,
        )

        response.headers["Cache-Control"] = "no-store"
        return response

    app.register_blueprint(bp)
    return True

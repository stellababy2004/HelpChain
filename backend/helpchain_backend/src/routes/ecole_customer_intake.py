"""Disabled-by-default customer qualification preview."""

import json
import os

from flask import Blueprint, abort, jsonify, make_response, render_template, request
from flask_limiter import Limiter
from flask_wtf.csrf import CSRFProtect, generate_csrf

from ..services.ecole_sales.customer_intake import prepare_customer_request
from ..services.ecole_sales.validation import MAX_BODY

HOST = "ecole.helpchain.live"
ORIGIN = "https://" + HOST


def enabled():
    return (
        os.environ.get("SCHOOL_PILOT_MODE") == "true"
        and os.environ.get("HC_ECOLE_CUSTOMER_INTAKE") == "true"
    )


def strict_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("DUPLICATE_FIELD")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("INVALID_CONSTANT")


def register_customer_intake(app, limiter):
    if not enabled():
        return False

    if not isinstance(limiter, Limiter):
        raise RuntimeError("Real rate limiter required")

    if limiter not in app.extensions.get("limiter", set()):
        raise RuntimeError("Initialized limiter required")

    csrf = app.extensions.get("csrf")

    if not isinstance(csrf, CSRFProtect):
        raise RuntimeError("CSRF protection required")

    bp = Blueprint("ecole_customer_intake", __name__)

    @bp.get("/ecole/customer-request")
    @limiter.limit("30 per minute")
    def customer_form():
        if not enabled():
            abort(404)

        if request.host.lower() != HOST or not request.is_secure:
            abort(404)

        lang = request.args.get("lang", "bg")
        if lang not in {"bg", "fr", "en"}:
            lang = "bg"

        response = make_response(
            render_template(
                "ecole_customer_request.html",
                school_locale=lang,
                customer_csrf=generate_csrf(),
                customer_live=(
                    os.environ.get("HC_ECOLE_CUSTOMER_PERSIST") == "true"
                    and os.environ.get("HC_ECOLE_CUSTOMER_PRIVACY_READY") == "true"
                ),
            )
        )
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @bp.post("/api/ecole/customer-request")
    @limiter.limit("5 per minute")
    @limiter.shared_limit(
        "100 per day",
        scope="ecole_customer_global",
        key_func=lambda: "global",
    )
    def intake():
        if not enabled():
            abort(404)

        if request.host.lower() != HOST or not request.is_secure:
            abort(404)

        if request.headers.get("Origin") != ORIGIN:
            abort(403)

        if (
            app.config.get("WTF_CSRF_ENABLED") is not True
            or "POST" not in app.config.get("WTF_CSRF_METHODS", set())
            or app.config.get("WTF_CSRF_SSL_STRICT") is not True
            or not limiter.enabled
            or app.config.get("RATELIMIT_ENABLED", True) is not True
        ):
            abort(503)

        csrf.protect()

        if request.mimetype != "application/json":
            abort(415)

        length = request.content_length
        if length is None or length <= 0 or length > MAX_BODY:
            abort(413)

        raw = request.stream.read(MAX_BODY + 1)
        if len(raw) > MAX_BODY:
            abort(413)

        try:
            payload = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=strict_pairs,
                parse_constant=reject_constant,
            )
            result = prepare_customer_request(payload)
        except (ValueError, TypeError, RecursionError):
            return jsonify(error="INVALID_REQUEST"), 400

        receipt = None

        if os.environ.get("HC_ECOLE_CUSTOMER_PERSIST") == "true":
            if request.headers.get("X-HC-Customer-Mode") != "live-v1":
                response = jsonify(error="FORM_REFRESH_REQUIRED")
                response.status_code = 409
                response.headers["Cache-Control"] = "no-store"
                return response

            if os.environ.get("HC_ECOLE_CUSTOMER_PRIVACY_READY") != "true":
                response = jsonify(error="SERVICE_UNAVAILABLE")
                response.status_code = 503
                response.headers["Cache-Control"] = "no-store"
                return response

            from sqlalchemy.exc import SQLAlchemyError

            from backend.extensions import db

            from ..services.ecole_sales.customer_keys import load_customer_keys
            from ..services.ecole_sales.customer_queue import enqueue

            try:
                import base64
                import hmac

                from ..services.ecole_sales.customer_rate_limit import consume_request

                encryption_key, digest_key = load_customer_keys()

                if not app.testing and (
                    os.environ.get("HC_ECOLE_CUSTOMER_PROXY_VERIFIED") != "true"
                    or app.config.get("TRUST_PROXY_HEADERS") is not True
                ):
                    raise ValueError("PROXY_NOT_VERIFIED")

                quota_key = base64.b64decode(
                    os.environ.get("HC_ECOLE_CUSTOMER_QUOTA_KEY", ""),
                    altchars=b"-_",
                    validate=True,
                )

                if (
                    len(quota_key) != 32
                    or hmac.compare_digest(quota_key, digest_key)
                    or hmac.compare_digest(
                        quota_key, base64.urlsafe_b64decode(encryption_key)
                    )
                ):
                    raise ValueError("INVALID_QUOTA_KEY")

                if not consume_request(db.engine, request.remote_addr, quota_key):
                    response = jsonify(error="RATE_LIMITED")
                    response.status_code = 429
                    response.headers["Cache-Control"] = "no-store"
                    return response

                receipt = enqueue(
                    db.engine,
                    payload,
                    enabled=True,
                    encryption_key=encryption_key,
                    digest_key=digest_key,
                )
            except (ValueError, SQLAlchemyError):
                response = jsonify(error="SERVICE_UNAVAILABLE")
                response.status_code = 503
                response.headers["Cache-Control"] = "no-store"
                return response

        response = jsonify(
            preview_only=receipt is None,
            persisted=receipt is not None,
            **({"request_id": receipt["request_id"]} if receipt is not None else {}),
            qualification=result["qualification"],
            offer=result["offer"],
            human_review_required=True,
            send_authorized=False,
            crm_write_authorized=False,
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    app.register_blueprint(bp)
    return True

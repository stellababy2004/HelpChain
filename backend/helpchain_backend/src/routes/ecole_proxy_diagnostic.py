"""Opt-in staging proxy diagnostic. Never returns raw headers or addresses."""

import hmac
import os

from flask import abort, jsonify, request

HOST = "helpchain-ecole-staging.onrender.com"
PROBE_IP = "192.0.2.123"


def diagnostic():
    secret = os.environ.get("HC_ECOLE_PROXY_DIAG_TOKEN", "")
    supplied = request.headers.get("Authorization", "")
    if (
        os.environ.get("HC_ECOLE_STAGING") != "1"
        or os.environ.get("HC_ECOLE_PROXY_DIAG") != "true"
        or len(secret) < 32
        or not hmac.compare_digest(
            supplied.encode("utf-8"), ("Bearer " + secret).encode("utf-8")
        )
    ):
        abort(404)
    response = jsonify(
        https_ok=request.is_secure,
        host_ok=request.host.lower() == HOST,
        remote_present=bool(request.remote_addr),
        synthetic_ip_ignored=bool(request.remote_addr)
        and request.remote_addr != PROBE_IP,
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


def register_proxy_diagnostic(bp):
    bp.add_url_rule(
        "/_staging/ecole-proxy-diagnostic",
        "ecole_proxy_diagnostic",
        diagnostic,
        methods=["GET"],
    )

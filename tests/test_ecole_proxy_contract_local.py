"""Local-only proxy contract diagnostic; no application or database startup."""

from flask import Flask, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix


def make_app(trust):
    app = Flask(__name__)
    if trust:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.get("/diagnostic")
    def diagnostic():
        return jsonify(
            ip_ok=request.remote_addr == "192.0.2.10",
            https_ok=request.is_secure,
            host_ok=request.host == "helpchain-ecole-staging.onrender.com",
        )

    return app


def test_trusted_proxy_appends_authoritative_values():
    client = make_app(True).test_client()
    result = client.get(
        "/diagnostic",
        headers={
            "X-Forwarded-For": "198.51.100.99, 192.0.2.10",
            "X-Forwarded-Proto": "http, https",
            "X-Forwarded-Host": "example.invalid, helpchain-ecole-staging.onrender.com",
        },
    ).get_json()
    assert all(result.values())


def test_untrusted_headers_ignored():
    client = make_app(False).test_client()
    result = client.get(
        "/diagnostic",
        headers={
            "X-Forwarded-For": "192.0.2.10",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "helpchain-ecole-staging.onrender.com",
        },
    ).get_json()
    assert not any(result.values())


def test_proxyfix_alone_cannot_authenticate_proxy():
    client = make_app(True).test_client()
    result = client.get(
        "/diagnostic",
        headers={
            "X-Forwarded-For": "192.0.2.10",
            "X-Forwarded-Proto": "https",
            "X-Forwarded-Host": "helpchain-ecole-staging.onrender.com",
        },
    ).get_json()
    assert all(result.values())

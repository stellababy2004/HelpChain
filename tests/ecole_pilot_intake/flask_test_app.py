"""Explicit synthetic-only Flask integration. Never import in production startup."""
from pathlib import Path
from flask import Flask, Response, abort, request
from receiver import HOST, MAX_BODY, ROUTE, Receiver

def register_test_intake(app, receiver):
    # No actual HelpChain startup, database, mail, CSRF exemption, or config changes.
    if not app.testing or app.config.get("ECOLE_SYNTHETIC_TEST_INTAKE") is not True:
        return False

    def guard():
        if not app.testing or app.config.get("ECOLE_SYNTHETIC_TEST_INTAKE") is not True:
            abort(404)
        if request.host != HOST or request.remote_addr != "127.0.0.1":
            abort(403)

    def serve_demo():
        guard()
        return Response(
            Path(__file__).with_name("demo.html").read_bytes(),
            content_type="text/html; charset=utf-8",
            headers={
                "Cache-Control":"no-store", "X-Content-Type-Options":"nosniff",
                "Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'",
            },
        )

    def intake():
        guard()
        if request.content_length is not None and request.content_length > MAX_BODY:
            abort(413)
        return Response.from_app(receiver, request.environ)

    app.add_url_rule("/", "ecole_synthetic_demo", serve_demo, methods=["GET"])
    app.add_url_rule(ROUTE, "ecole_synthetic_post", intake, methods=["POST"])
    app.add_url_rule(ROUTE+"/csrf", "ecole_synthetic_csrf", intake, methods=["GET"])
    return True


def create_test_app(receiver, *, enabled=False):
    app=Flask(__name__, static_folder=None)
    app.config.update(TESTING=True, ECOLE_SYNTHETIC_TEST_INTAKE=enabled, MAX_CONTENT_LENGTH=MAX_BODY)
    register_test_intake(app, receiver)
    return app

import pytest
from flask import Flask

from backend.helpchain_backend.src.routes.main import _client_ip


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-Forwarded-For": "192.0.2.123"},
        {"X-Forwarded-For": "192.0.2.123, 198.51.100.10"},
    ],
)
def test_client_ip_ignores_untrusted_forwarded_headers(headers):
    app = Flask(__name__)

    with app.test_request_context(
        "/",
        headers=headers,
        environ_base={"REMOTE_ADDR": "203.0.113.10"},
    ):
        assert _client_ip() == "203.0.113.10"


def test_client_ip_missing_remote_address():
    app = Flask(__name__)

    with app.test_request_context(
        "/", environ_overrides={"REMOTE_ADDR": None}
    ):
        assert _client_ip() == "unknown"

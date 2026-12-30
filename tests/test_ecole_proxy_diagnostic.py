"""Isolated diagnostic gate tests; no DB or full application imports."""

import importlib.util
from pathlib import Path

from flask import Blueprint, Flask

PATH = (
    Path(__file__).resolve().parents[1]
    / "backend/helpchain_backend/src/routes/ecole_proxy_diagnostic.py"
)
SPEC = importlib.util.spec_from_file_location("proxy_diagnostic", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def test_diagnostic_gates_and_boolean_response(monkeypatch):
    app = Flask(__name__)
    bp = Blueprint("probe", __name__)
    MODULE.register_proxy_diagnostic(bp)
    app.register_blueprint(bp)
    client = app.test_client()
    path = "/_staging/ecole-proxy-diagnostic"
    token = "synthetic-test-token-" * 3
    headers = {"Authorization": "Bearer " + token}
    for key in ("HC_ECOLE_STAGING", "HC_ECOLE_PROXY_DIAG", "HC_ECOLE_PROXY_DIAG_TOKEN"):
        monkeypatch.delenv(key, raising=False)
    assert client.get(path, headers=headers).status_code == 404
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.setenv("HC_ECOLE_PROXY_DIAG", "true")
    monkeypatch.setenv("HC_ECOLE_PROXY_DIAG_TOKEN", "short")
    assert client.get(path, headers=headers).status_code == 404
    monkeypatch.setenv("HC_ECOLE_PROXY_DIAG_TOKEN", token)
    assert client.get(path).status_code == 404
    assert (
        client.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 404
    )
    response = client.get(path, headers=headers, base_url="https://" + MODULE.HOST)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.get_json() == dict(
        https_ok=True, host_ok=True, remote_present=True, synthetic_ip_ignored=True
    )
    response = client.get(
        path, headers=headers, environ_overrides={"REMOTE_ADDR": MODULE.PROBE_IP}
    )
    assert response.get_json()["synthetic_ip_ignored"] is False
    monkeypatch.setenv("HC_ECOLE_STAGING", "0")
    assert client.get(path, headers=headers).status_code == 404

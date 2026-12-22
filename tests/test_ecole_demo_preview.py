"""Verify the synthetic preview without real customer data or external services."""

import importlib.util
import os
from pathlib import Path
from unittest.mock import patch

from flask import Blueprint, Flask

PATH = (
    Path(__file__).resolve().parents[1]
    / "backend/helpchain_backend/src/routes/ecole_demo_preview.py"
)
SPEC = importlib.util.spec_from_file_location("ecole_preview", PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
APP = Flask(__name__)
BP = Blueprint("main", __name__)
MODULE.register_demo_preview(BP)
APP.register_blueprint(BP)

STAGE = "https://helpchain-ecole-staging.onrender.com"
PROD = "https://ecole.helpchain.live"
ROUTE = "/demo-ecole-preview"
FLAGS = {"HC_ECOLE_STAGING": "1", "HC_ECOLE_DEMO_PREVIEW": "true"}


def test_guards():
    with APP.test_client() as client:
        with patch.dict(os.environ, {}, clear=True):
            assert client.get(ROUTE, base_url=STAGE).status_code == 404
        with patch.dict(os.environ, FLAGS, clear=True):
            assert client.get(ROUTE, base_url=PROD).status_code == 404
            assert (
                client.get(ROUTE, base_url=STAGE.replace("https:", "http:")).status_code
                == 404
            )
            assert client.post(ROUTE, base_url=STAGE).status_code == 405
            assert client.get(ROUTE + "/unknown.js", base_url=STAGE).status_code == 404
            res = client.get(ROUTE, base_url=STAGE)
            assert res.status_code == 200
            assert res.headers["X-Robots-Tag"] == "noindex, nofollow"
            assert b"connect-src 'none'" in res.data
            assert b'src="/demo-ecole-preview/demo.js"' in res.data
            assert b"script-src 'self'" in res.data
            assert b"<script>" not in res.data
            assert client.get(ROUTE + "/demo.js", base_url=STAGE).status_code == 200


def test_canonical_app_registration(app, monkeypatch):
    """Use the repository's isolated SQLite test fixture and actual blueprint."""
    for key, value in FLAGS.items():
        monkeypatch.setenv(key, value)
    with app.test_client() as client:
        res = client.get(ROUTE, base_url=STAGE)
        assert res.status_code == 200
        assert res.headers["X-Robots-Tag"] == "noindex, nofollow"
        assert b"connect-src 'none'" in res.data
        assert client.get(ROUTE + "/demo.js", base_url=STAGE).status_code == 200
        assert client.get(ROUTE, base_url=PROD).status_code == 404
        monkeypatch.delenv("HC_ECOLE_DEMO_PREVIEW")
        assert client.get(ROUTE, base_url=STAGE).status_code == 404


if __name__ == "__main__":
    test_guards()
    print("PASS: staged preview GET only; disabled by default; exact host and HTTPS")

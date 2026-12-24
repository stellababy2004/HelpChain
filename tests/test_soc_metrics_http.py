import secrets

from sqlalchemy import text
from backend.extensions import db


def test_metrics_http(app, client):
    assert app.config["TESTING"] is True

    with app.app_context():
        assert db.engine.url.get_backend_name() == "sqlite"

        db.session.execute(
            text(
                "CREATE TABLE IF NOT EXISTS guardrail_counters "
                '("key" TEXT PRIMARY KEY, value INTEGER NOT NULL)'
            )
        )
        db.session.commit()

    token = secrets.token_hex(32)
    wrong_token = secrets.token_hex(32)
    app.config["METRICS_TOKEN"] = token

    routes = [
        rule.rule
        for rule in app.url_map.iter_rules()
        if rule.endpoint.endswith(".metrics")
    ]
    assert len(routes) == 1
    url = routes[0]

    assert client.get(url).status_code == 403
    assert client.get(url, query_string={"token": token}).status_code == 403

    assert (
        client.get(url, headers={"Authorization": f"Bearer {wrong_token}"}).status_code
        == 403
    )

    response = client.get(
        url,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200
    assert b"tenant_leak_total" in response.data

    app.config["METRICS_TOKEN"] = ""
    assert (
        client.get(
            url,
            headers={"Authorization": f"Bearer {token}"},
        ).status_code
        == 403
    )

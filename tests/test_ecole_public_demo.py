PUBLIC = "https://ecole.helpchain.live"
STAGING = "https://helpchain-ecole-staging.onrender.com"
ROUTE = "/demo-ecole"


def test_public_demo_disabled(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    monkeypatch.delenv("HC_ECOLE_PUBLIC_DEMO", raising=False)
    assert client.get(ROUTE, base_url=PUBLIC).status_code == 404


def test_public_demo_isolation(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    monkeypatch.setenv("HC_ECOLE_PUBLIC_DEMO", "true")
    monkeypatch.setenv("HC_ECOLE_PUBLIC_INTAKE", "true")
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.setenv("HC_ECOLE_DEMO_PREVIEW", "true")

    res = client.get(ROUTE, base_url=PUBLIC)
    assert res.status_code == 200
    assert b"ecole-test-csrf" not in res.data
    assert b"connect-src 'none'" in res.data
    assert "connect-src 'none'" in res.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in res.headers["Content-Security-Policy"]
    assert b"/demo-ecole/demo.js" in res.data
    assert res.headers["Cache-Control"] == "no-store"
    assert res.headers["X-Robots-Tag"] == "noindex, nofollow"

    assert client.get(ROUTE + "/demo.js", base_url=PUBLIC).status_code == 200
    assert client.get(ROUTE + "/unknown.js", base_url=PUBLIC).status_code == 404
    assert client.get(ROUTE, base_url=STAGING).status_code == 404
    assert client.get(ROUTE, base_url="https://helpchain.live").status_code == 404
    assert client.get(ROUTE, base_url="http://ecole.helpchain.live").status_code == 404
    assert client.post(ROUTE, base_url=PUBLIC).status_code == 405
    assert client.get("/demo-ecole-preview", base_url=PUBLIC).status_code == 404

    monkeypatch.setenv("SCHOOL_PILOT_MODE", "false")
    assert client.get(ROUTE, base_url=PUBLIC).status_code == 404


def test_public_director_card(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    monkeypatch.delenv("HC_ECOLE_PUBLIC_DEMO", raising=False)

    assert b"school-director-title" not in client.get("/", base_url=PUBLIC).data

    monkeypatch.setenv("HC_ECOLE_PUBLIC_DEMO", "true")

    for lang in ("bg", "fr", "en"):
        res = client.get("/?lang=" + lang, base_url=PUBLIC)
        assert res.status_code == 200
        assert b'id="school-director-title"' in res.data
        assert b'href="/demo-ecole"' in res.data
        assert b'href="/demo-ecole-preview"' not in res.data

    res = client.get(ROUTE, base_url=PUBLIC)
    policies = res.headers.getlist("Content-Security-Policy")

    assert len(policies) == 2
    assert any("connect-src 'none'" in v for v in policies)
    assert any("object-src 'none'" in v for v in policies)
    assert any("frame-ancestors 'none'" in v for v in policies)

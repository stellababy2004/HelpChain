"""The school landing page must never replace HelpChain's main homepage."""


def test_school_staging_root_shows_school_landing(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    response = client.get("/", headers={"Host": "helpchain-ecole-staging.onrender.com"})
    assert response.status_code == 200
    assert b"school_preview_language.js" in response.data
    assert b"/teachers/" in response.data
    assert b"/parents/" in response.data


def test_main_host_not_overridden_even_with_school_flag(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    response = client.get("/", headers={"Host": "helpchain.live"})
    assert b"school_preview_language.js" not in response.data


def test_staging_host_is_school_even_when_pilot_flag_disabled(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "false")
    response = client.get("/", headers={"Host": "helpchain-ecole-staging.onrender.com"})
    assert response.status_code == 200
    assert b"school_preview_language.js" in response.data


def test_school_custom_domain_requires_pilot_flag(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "false")
    response = client.get("/", headers={"Host": "ecole.helpchain.live"})
    assert b"school_preview_language.js" not in response.data

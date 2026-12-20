def test_school_help_center_languages(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    for lang, title in (("bg", "Помощен център"), ("fr", "Centre d’aide")):
        response = client.get(
            f"/help?lang={lang}", base_url="https://ecole.helpchain.live"
        )
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert title in html
        assert html.count("<details>") == 8
        assert f'<html lang="{lang}">' in html
        assert 'name="robots" content="noindex"' in html


def test_school_help_center_host_isolation(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    assert client.get("/help", base_url="https://helpchain.live").status_code == 404
    assert (
        client.get(
            "/help", base_url="https://helpchain-ecole-staging.onrender.com"
        ).status_code
        == 200
    )
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "false")
    assert (
        client.get("/help", base_url="https://ecole.helpchain.live").status_code == 404
    )


def test_school_help_center_link(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    response = client.get("/?lang=bg", base_url="https://ecole.helpchain.live")
    assert b"/help?lang=bg" in response.data

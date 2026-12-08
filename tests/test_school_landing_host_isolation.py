"""The school landing page must never replace HelpChain's main homepage."""


def test_school_landing_has_localized_indexable_metadata(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    base_url = "https://ecole.helpchain.live"
    expected = {
        "bg": "Платформа за български училища в чужбина",
        "fr": "Communication école-parents",
        "en": "School-parent communication platform",
    }
    for locale, title_fragment in expected.items():
        response = client.get(f"/?lang={locale}", base_url=base_url)
        html = response.get_data(as_text=True)
        assert response.status_code == 200
        assert f'<html lang="{locale}">' in html
        assert title_fragment in html
        assert html.count("<h1") == 1
        assert f'href="{base_url}/?lang={locale}"' in html
        for alternate in ("bg-BG", "fr-FR", "en", "x-default"):
            assert f'hreflang="{alternate}"' in html
        assert 'property="og:title"' in html
        assert 'name="description"' in html


def test_school_private_routes_are_noindex(client):
    for path in ("/parents/", "/teachers/", "/parents/access/example-token"):
        response = client.get(path)
        assert response.headers.get("X-Robots-Tag") == "noindex, nofollow", path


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

from backend.helpchain_backend.src.routes import main


def test_public_onboarding_never_loads_private_metrics(app, monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Private onboarding data accessed")

    monkeypatch.setattr(main, "_build_premium_onboarding_context", forbidden)
    monkeypatch.setattr(main, "_safe_model_count", forbidden)
    monkeypatch.setattr(main, "_safe_find_public_structure", forbidden)

    response = app.test_client().get("/onboarding/premium")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Structure de demonstration" in html
    assert "Exemple illustratif" in html

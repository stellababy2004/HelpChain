from io import BytesIO
from urllib.parse import urlparse

from PIL import Image


def test_school_manifest_is_installable_without_a_service_worker(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    for host in ("ecole.helpchain.live", "helpchain-ecole-staging.onrender.com"):
        base = f"https://{host}"
        page = client.get("/", base_url=base)
        assert page.status_code == 200
        html = page.get_data(as_text=True)
        assert html.count('rel="manifest"') == 1
        assert 'href="/static/school-manifest.webmanifest"' in html
        assert 'rel="apple-touch-icon" sizes="180x180"' in html
        assert "pwa-install-prompt.js" not in html
        assert "serviceWorker" not in html
        response = client.get("/static/school-manifest.webmanifest", base_url=base)
        assert response.status_code == 200
        assert response.mimetype in {"application/manifest+json", "application/json"}
        manifest = response.get_json(force=True)
        assert manifest["name"] == "HelpChain \u00c9cole"
        assert manifest["id"] == "/school-ecole"
        assert manifest["start_url"] == manifest["scope"] == "/"
        assert manifest["display"] == "standalone"
        assert "shortcuts" not in manifest
        assert "share_target" not in manifest
        assert {icon["sizes"] for icon in manifest["icons"]} == {"192x192", "512x512"}
        for icon in manifest["icons"] + [
            {"src": "/static/icons/helpchain-logo-180.png", "sizes": "180x180"}
        ]:
            assert not urlparse(icon["src"]).netloc
            asset = client.get(icon["src"], base_url=base)
            assert asset.status_code == 200
            assert asset.mimetype == "image/png"
            with Image.open(BytesIO(asset.data)) as image:
                actual_size = image.size
            assert actual_size == tuple(map(int, icon["sizes"].split("x")))


def test_school_pwa_does_not_replace_main_site_manifest(client, monkeypatch):
    monkeypatch.setenv("SCHOOL_PILOT_MODE", "true")
    response = client.get("/", base_url="https://helpchain.live")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'href="/static/manifest.json"' in html
    assert "school-manifest.webmanifest" not in html

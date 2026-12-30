from collections import Counter
import struct
from urllib.parse import urlsplit
from bs4 import BeautifulSoup
import pytest


@pytest.mark.parametrize("locale", ("fr", "bg", "en"))
@pytest.mark.parametrize(
    "route, modules",
    [
        ("/", {"workspace": 2, "reporting": 1}),
        ("/comment-ca-marche", {"partners": 1}),
        ("/deploiement", {"deployment": 1}),
        ("/pilotage-indicateurs", {"pilotage": 2}),
        ("/securite", {"security": 1}),
    ],
)
def test_localized_public_demo_images(app, locale, route, modules):
    with app.test_client() as client:
        with client.session_transaction() as session:
            session["lang"] = locale
        response = client.get(route)
        assert response.status_code == 200
        assert response.headers["Content-Language"] == locale
        soup = BeautifulSoup(response.data, "html.parser")
        images = soup.select('img[src*="helpchain-public-demo-"]')
        actual = Counter(urlsplit(img["src"]).path.rsplit("/", 1)[-1] for img in images)
        expected = Counter(
            {f"helpchain-public-demo-{m}-{locale}.png": n for m, n in modules.items()}
        )
        assert actual == expected
        for src in {img["src"] for img in images}:
            asset = client.get(src)
            assert asset.status_code == 200
            assert asset.data.startswith(b"\x89PNG\r\n\x1a\n")
            assert struct.unpack(">II", asset.data[16:24]) == (1774, 887)

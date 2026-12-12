"""Parent rate-limit page stays localized without weakening the throttle."""


def test_parent_request_link_rate_limit_has_friendly_french_page(client):
    responses = [
        client.post("/parents/request-link", data={"email": "unknown@example.invalid"})
        for _ in range(4)
    ]
    assert [r.status_code for r in responses] == [200, 200, 200, 429]
    assert "Trop de tentatives" in responses[-1].get_data(as_text=True)
    assert responses[-1].headers["Cache-Control"] == "no-store"
    assert responses[-1].headers.get("Retry-After")


def test_parent_request_link_rate_limit_has_friendly_bulgarian_page(client):
    responses = [
        client.post(
            "/parents/request-link?lang=bg",
            data={"email": "unknown@example.invalid"},
        )
        for _ in range(4)
    ]
    assert [r.status_code for r in responses] == [200, 200, 200, 429]
    assert "Твърде много опити" in responses[-1].get_data(as_text=True)

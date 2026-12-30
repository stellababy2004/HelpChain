import pytest

from backend.helpchain_backend.src.services.ecole_sales.customer_intake import (
    prepare_customer_request,
)


def payload():
    return {
        "email": "director@example.invalid",
        "organization": "SYNTHETIC SCHOOL",
        "language": "fr",
        "contact_requested": True,
        "qualification": {
            "role": "director",
            "classes": "1-3",
            "start": "one_month",
            "budget": "to_discuss",
            "organisation_type": "school_france",
        },
    }


@pytest.mark.parametrize("language", ["bg", "fr", "en"])
def test_qualified_customer(language):
    data = payload()
    data["language"] = language
    result = prepare_customer_request(data)

    assert result["source"] == "ecole_sales"
    assert result["qualification"]["category"] == "PILOT_PRIORITY"
    assert result["offer"]["indicative_annual_eur"] == 1200
    assert result["offer"]["status"] == "DRAFT_REVIEW"
    assert result["offer"]["human_review_required"] is True
    assert result["offer"]["commercial_terms_confirmed"] is False
    assert result["send_authorized"] is False
    assert result["crm_write_authorized"] is False
    assert data["email"] not in str(result)


def test_incomplete_qualification():
    data = payload()
    data["qualification"]["budget"] = "unknown"
    result = prepare_customer_request(data)
    assert result["qualification"]["category"] == "NEEDS_CLARIFICATION"
    assert result["offer"]["indicative_annual_eur"] is None


def test_future_customer():
    data = payload()
    data["qualification"]["start"] = "later_or_unknown"
    result = prepare_customer_request(data)
    assert result["qualification"]["category"] == "NURTURE"
    assert result["send_authorized"] is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("email", "invalid"),
        ("email", None),
        ("email", "a@example.invalid" + chr(13) + chr(10) + "Injected"),
        ("email", "a@example.invalid" + chr(0)),
        ("email", "a@example.invalid" + chr(92) + "Injected"),
        ("email", "a" * 256 + "@example.invalid"),
        ("email", "a@example.invalid" + chr(10) + "Injected"),
        ("organization", ""),
        ("organization", "A" * 161),
        ("organization", "School" + chr(0) + "Injected"),
        ("language", "xx"),
        ("language", []),
        ("contact_requested", False),
        ("contact_requested", "true"),
        ("qualification", {}),
        ("qualification", None),
    ],
)
def test_invalid_customer(field, value):
    data = payload()
    data[field] = value
    with pytest.raises(ValueError):
        prepare_customer_request(data)


@pytest.mark.parametrize(
    "field",
    [
        "send_authorized",
        "crm_write_authorized",
        "price",
        "student_data",
    ],
)
def test_unexpected_fields_rejected(field):
    data = payload()
    data[field] = True
    with pytest.raises(ValueError):
        prepare_customer_request(data)

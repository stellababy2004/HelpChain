import pytest
from backend.mail_service import _validate_email_context


def test_school_notice_context_accepts_only_neutral_fields():
    context = {
        "school_name": "Test school",
        "locale": "bg",
        "portal_url": "https://school.example.invalid/parents/",
        "kind": "announcement",
    }
    assert (
        _validate_email_context("emails/parent_school_notice.html", context) == context
    )
    with pytest.raises(ValueError):
        _validate_email_context(
            "emails/parent_school_notice.html", {**context, "body": "private message"}
        )
    with pytest.raises(ValueError):
        _validate_email_context(
            "emails/parent_school_notice.html", {**context, "structure_id": 1}
        )

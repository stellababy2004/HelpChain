"""Customer qualification only. No persistence or sending."""

import re

from .qualification import qualify

FIELDS = {"email", "organization", "language", "qualification", "contact_requested"}


def prepare_customer_request(payload):
    if not isinstance(payload, dict) or set(payload) != FIELDS:
        raise ValueError("INVALID_FIELDS")

    email = payload["email"]
    organization = payload["organization"]
    language = payload["language"]

    if not isinstance(email, str):
        raise ValueError("INVALID_EMAIL")

    if any(ord(c) < 32 or ord(c) == 127 or ord(c) == 92 for c in email):
        raise ValueError("INVALID_EMAIL")

    email = email.strip().lower()
    if len(email) > 255 or not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", email):
        raise ValueError("INVALID_EMAIL")

    if not isinstance(organization, str):
        raise ValueError("INVALID_ORGANIZATION")

    organization = organization.strip()
    if not 2 <= len(organization) <= 160:
        raise ValueError("INVALID_ORGANIZATION")

    if any(ord(c) < 32 or ord(c) == 127 for c in organization):
        raise ValueError("INVALID_ORGANIZATION")

    if not isinstance(language, str) or language not in {"bg", "fr", "en"}:
        raise ValueError("INVALID_LANGUAGE")

    if payload["contact_requested"] is not True:
        raise ValueError("CONTACT_REQUEST_REQUIRED")

    answers = payload["qualification"]
    result = qualify(answers)
    eligible = result["category"] == "PILOT_PRIORITY"

    return {
        "source": "ecole_sales",
        "qualification": result,
        "offer": {
            "status": "DRAFT_REVIEW" if eligible else "QUALIFICATION_REQUIRED",
            "indicative_annual_eur": 1200 if eligible else None,
            "human_review_required": True,
            "commercial_terms_confirmed": False,
        },
        "send_authorized": False,
        "crm_write_authorized": False,
    }

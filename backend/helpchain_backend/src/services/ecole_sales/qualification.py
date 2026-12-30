"""Deterministic qualification, never an authorization or a commercial offer."""

from .validation import ENUMS, exact_validate


def qualify(answers):
    if not isinstance(answers, dict) or set(answers) != set(ENUMS):
        raise ValueError("INVALID_QUALIFICATION")
    if any(
        value is not None and not isinstance(value, str) or value not in ENUMS[key]
        for key, value in answers.items()
    ):
        raise ValueError("INVALID_QUALIFICATION")
    q = answers
    missing = []
    if q["organisation_type"] not in {
        "bulgarian_abroad",
        "school_france",
        "education_association",
    }:
        missing.append("ORG_CHECK")
    if q["role"] not in {"director", "board"}:
        missing.append("DECISION_CONTACT")
    if q["classes"] in {None, "unknown"}:
        missing.append("CLASS_COUNT")
    if q["start"] is None:
        missing.append("TIMELINE")
    if q["budget"] in {None, "unknown"}:
        missing.append("BUDGET")
    if missing:
        category = "NEEDS_CLARIFICATION"
    elif q["start"] == "later_or_unknown" or q["budget"] == "none":
        category = "NURTURE"
    else:
        category = "PILOT_PRIORITY"
    reasons = (
        missing
        or (["FUTURE_TIMELINE"] if q["start"] == "later_or_unknown" else [])
        + (["NO_BUDGET"] if q["budget"] == "none" else [])
        or ["PILOT_DISCUSSION"]
    )
    return {"category": category, "reasons": reasons, "human_review_required": True}


def qualify_synthetic_payload(payload):
    exact_validate(payload)
    return qualify(payload["qualification"])

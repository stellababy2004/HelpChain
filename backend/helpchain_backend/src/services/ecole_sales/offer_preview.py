"""Synthetic internal offer preview; no network, writes or sending."""

from .qualification import qualify_synthetic_payload
from .validation import exact_validate


def preview(payload):
    rid = exact_validate(payload)
    result = qualify_synthetic_payload(payload)
    q = payload["qualification"]
    eligible = result["category"] == "PILOT_PRIORITY"
    return dict(
        request_id=rid,
        language=payload["language"],
        synthetic=True,
        status="DRAFT_REVIEW" if eligible else "QUALIFICATION_REQUIRED",
        indicative_annual_eur=1200 if eligible else None,
        organisation_type=q["organisation_type"],
        classes=q["classes"],
        start=q["start"],
        scope=payload["proposal"]["scope"],
        success_metric=payload["proposal"]["success_metric"],
        next_decision=payload["proposal"]["next_decision"],
        human_review_required=True,
        commercial_terms_confirmed=False,
        send_authorized=False,
        crm_write_authorized=False,
    )

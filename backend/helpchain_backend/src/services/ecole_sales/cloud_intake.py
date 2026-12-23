"""Synthetic cloud intake core. No external writes."""

import json

from .offer_preview import preview
from .qualification import qualify_synthetic_payload
from .validation import (
    MAX_BODY,
    exact_validate,
    reject_constant,
    strict_pairs,
)


def process(raw, *, enabled=False):
    if enabled is not True:
        raise PermissionError("INTAKE_DISABLED")

    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_BODY:
        raise ValueError("INVALID_BODY")

    payload = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=strict_pairs,
        parse_constant=reject_constant,
    )

    rid = exact_validate(payload)
    qualification = qualify_synthetic_payload(payload)
    offer = preview(payload)

    return {
        "request_id": rid,
        "synthetic": True,
        "qualification": qualification,
        "offer": offer,
        "human_review_required": True,
        "send_authorized": False,
        "production_write_authorized": False,
    }

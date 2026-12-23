#!/usr/bin/env python3
"""Isolated test-only WSGI request receiver. No integrations or external writes.
Run: python HelpChain-Ecole-Test-Intake.py --self-test request.json
No public listener; never mount in production. SQLite is test-only.
"""

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import unittest
from datetime import datetime
from pathlib import Path

SOURCE = "collection://00000000-0000-0000-0000-000000000000"
FLAGS = (
    "contact_authorized",
    "crm_write_authorized",
    "send_authorized",
    "calendar_write_authorized",
)
FIELDS = (
    "Organization",
    "Scope",
    "Type",
    "Qualification",
    "Stage",
    "📧 Email",
    "📝 Notes",
    "✅ Next Action",
)
ENUMS = {
    "role": {"director", "teacher", "board", "other", None},
    "classes": {"1-3", "4-8", "9+", "unknown", None},
    "start": {"one_month", "three_months", "later_or_unknown", None},
    "budget": {"unknown", "to_discuss", "none", None},
    "organisation_type": {
        "bulgarian_abroad",
        "school_france",
        "education_association",
        "other",
        None,
    },
}
ID_RE = re.compile(
    r"HC-ECOLE-TEST-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\Z|HC-ECOLE-TEST-[0-9a-f]{32}\Z"
)


class Blocked(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def canonical_digest(payload):
    return hashlib.sha256(
        json.dumps(
            payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")
        ).encode()
    ).hexdigest()


def validate(p):
    require(isinstance(p, dict), "INVALID_OBJECT")
    require(p.get("schema") == "hc.ecole.pilot-test.v1", "INVALID_SCHEMA")
    require(
        p.get("synthetic") is True and p.get("source") == "offline_ecole_demo",
        "NOT_SYNTHETIC",
    )
    rid = p.get("request_id")
    require(isinstance(rid, str) and ID_RE.fullmatch(rid), "INVALID_ID")
    require(
        p.get("organisation") == "DEMO SCHOOL - SYNTHETIC"
        and p.get("email") == "school@example.invalid",
        "REAL_OR_UNEXPECTED_CONTACT",
    )
    require(
        p.get("status") == "TEST_REVIEW_ONLY" and all(p.get(k) is False for k in FLAGS),
        "WRITE_OR_CONTACT_NOT_ALLOWED",
    )
    require(
        p.get("language") in {"bg", "fr"} and p.get("scenario") == "missed_lesson",
        "INVALID_SCENARIO",
    )
    timestamp = p.get("created_at")
    try:
        require(
            isinstance(timestamp, str)
            and datetime.fromisoformat(timestamp.replace("Z", "+00:00")).tzinfo
            is not None,
            "INVALID_TIMESTAMP",
        )
    except (ValueError, TypeError):
        raise Blocked("INVALID_TIMESTAMP") from None
    q = p.get("qualification")
    require(isinstance(q, dict) and set(q) == set(ENUMS), "INVALID_QUALIFICATION")
    for k, values in ENUMS.items():
        require(q[k] is None or isinstance(q[k], str), "INVALID_QUALIFICATION_VALUE")
        require(q[k] in values, "INVALID_QUALIFICATION_VALUE")
    prop = p.get("proposal")
    require(
        isinstance(prop, dict)
        and prop.get("commercial_terms_confirmed") is False
        and type(prop.get("indicative_price_eur")) is int
        and prop["indicative_price_eur"] == 0,
        "UNCONFIRMED_TERMS_VIOLATION",
    )
    for k in ("scope", "success_metric", "next_decision"):
        require(
            isinstance(prop.get(k), str) and 0 < len(prop[k]) <= 2000,
            "INVALID_PROPOSAL",
        )
    c = p.get("crm_preview")
    require(
        isinstance(c, dict)
        and c.get("data_source") == SOURCE
        and c.get("operation") == "DRY_RUN_ONLY",
        "WRONG_TARGET",
    )
    f = c.get("properties")
    require(isinstance(f, dict) and set(f) == set(FIELDS), "SCHEMA_MISMATCH")
    require(all(isinstance(v, str) for v in f.values()), "INVALID_FIELD_TYPE")
    require(
        all(
            f.get(k) == v
            for k, v in {
                "Organization": p["organisation"],
                "📧 Email": p["email"],
                "Scope": "HelpChain",
                "Type": "School",
                "Qualification": "Potential",
                "Stage": "🔥 New Lead",
            }.items()
        ),
        "PROPERTY_CONFLICT",
    )
    require(
        rid in f["📝 Notes"] and "SYNTHETIC / DO NOT IMPORT" in f["📝 Notes"],
        "MISSING_MARKER",
    )
    follow = c.get("follow_up")
    require(
        isinstance(follow, dict)
        and follow.get("kind") == "review_pilot_request"
        and follow.get("owner") == "Reviewer"
        and "date" in follow
        and follow["date"] is None
        and follow.get("calendar_event_created") is False,
        "INVALID_FOLLOW_UP",
    )
    return rid


TEMPLATES = {
    "bg": {
        "pilot": "Един клас, две учебни седмици. Учителят публикува примерни материали; родителят ги намира в класа.",
        "metric": "Сравнение на повторните запитвания за материали и време за една публикация преди и след пробата.",
        "now": "Уточнете подходящ клас и начална дата до един месец.",
        "soon": "Уточнете подходящ клас и начална дата в следващите три месеца.",
        "later": "Уточнете готовността за старт преди планиране.",
        "board": "Потвърдете кой взема решението и одобрява разхода.",
        "director": "Потвърдете обхвата и начина на одобрение с ръководството.",
        "noBudget": "Няма предвиден бюджет; не обещаваме безплатен пилот.",
        "unknownBudget": "Бюджетът остава непотвърден.",
        "knownBudget": "Конкретният бюджет и условията остават за потвърждение.",
    },
    "fr": {
        "pilot": "Une classe pendant deux semaines de cours. L’enseignant publie des supports d’exemple et le parent les retrouve dans la classe.",
        "metric": "Comparer les demandes répétées de supports et le temps de publication avant et après l’essai.",
        "now": "Préciser une classe et une date de démarrage dans un mois.",
        "soon": "Préciser une classe et une date de démarrage dans les trois prochains mois.",
        "later": "Clarifier la disponibilité avant de planifier.",
        "board": "Confirmer la personne décisionnaire et le circuit de validation du budget.",
        "director": "Confirmer le périmètre et le circuit d’approbation avec la direction.",
        "noBudget": "Aucun budget prévu ; aucun pilote gratuit n’est promis.",
        "unknownBudget": "Le budget reste à confirmer.",
        "knownBudget": "Le budget précis et les conditions restent à confirmer.",
    },
}
import hmac
import io
import secrets
import sqlite3
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.cookies import SimpleCookie

ROUTE = "/api/ecole/pilot-test"
HOST = "127.0.0.1:8765"
ORIGIN = "http://" + HOST
MAX_BODY = 16384


def exact_validate(p):
    rid = validate(p)
    q = p["qualification"]
    t = TEMPLATES[p["language"]]
    decision = " ".join(
        (
            t[{"one_month": "now", "three_months": "soon"}.get(q["start"], "later")],
            t["director" if q["role"] == "director" else "board"],
            t[
                {"none": "noBudget", "to_discuss": "knownBudget"}.get(
                    q["budget"], "unknownBudget"
                )
            ],
        )
    )
    # Compare against a fully reconstructed demo request: no arbitrary text or extra keys.
    expected = dict(
        schema="hc.ecole.pilot-test.v1",
        request_id=rid,
        synthetic=True,
        source="offline_ecole_demo",
        created_at=p["created_at"],
        language=p["language"],
        organisation="DEMO SCHOOL - SYNTHETIC",
        email="school@example.invalid",
        scenario="missed_lesson",
        qualification=q,
        proposal=dict(
            scope=t["pilot"],
            success_metric=t["metric"],
            next_decision=decision,
            indicative_price_eur=0,
            commercial_terms_confirmed=False,
        ),
        crm_preview=dict(
            data_source=SOURCE,
            operation="DRY_RUN_ONLY",
            properties={
                "Organization": "DEMO SCHOOL - SYNTHETIC",
                "Scope": "HelpChain",
                "Type": "School",
                "Qualification": "Potential",
                "Stage": "🔥 New Lead",
                "📧 Email": "school@example.invalid",
                "📝 Notes": rid + " | SYNTHETIC / DO NOT IMPORT | " + decision,
                "✅ Next Action": "Review request and verify organisation, domain, contact and duplicates before any write.",
            },
            follow_up=dict(
                kind="review_pilot_request",
                owner="Reviewer",
                date=None,
                calendar_event_created=False,
            ),
        ),
        status="TEST_REVIEW_ONLY",
        **{k: False for k in FLAGS},
    )
    require(canonical_digest(p) == canonical_digest(expected), "UNEXPECTED_CONTENT")
    require(
        re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", p["created_at"]),
        "INVALID_TIMESTAMP",
    )
    return "HC-ECOLE-TEST-" + rid.removeprefix("HC-ECOLE-TEST-").replace("-", "")


def strict_pairs(pairs):
    result = {}
    for k, v in pairs:
        require(k not in result, "DUPLICATE_JSON_KEY")
        result[k] = v
    return result


def reject_constant(_):
    raise Blocked("INVALID_JSON")

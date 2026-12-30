"""Synthetic intake queue. Explicit database engine required."""

import json

from sqlalchemy import (
    CheckConstraint,
    Column,
    MetaData,
    String,
    Table,
    Text,
    insert,
    select,
)
from sqlalchemy.exc import IntegrityError

from .cloud_intake import process
from .validation import canonical_digest

metadata = MetaData()

queue = Table(
    "ecole_synthetic_sales_queue",
    metadata,
    Column("request_id", String(80), primary_key=True),
    Column("digest", String(64), nullable=False),
    Column("payload", Text, nullable=False),
    Column("status", String(24), nullable=False),
    CheckConstraint(
        "status IN ('PENDING','REVIEW_REQUIRED','VERIFIED')",
        name="ck_ecole_sales_status",
    ),
)


def enqueue(engine, raw, *, enabled=False):
    result = process(raw, enabled=enabled)
    payload = json.loads(raw.decode("utf-8"))
    rid = result["request_id"]
    digest = canonical_digest(payload)

    try:
        with engine.begin() as conn:
            conn.execute(
                insert(queue).values(
                    request_id=rid,
                    digest=digest,
                    payload=json.dumps(payload, ensure_ascii=False),
                    status="PENDING",
                )
            )
        return {"request_id": rid, "created": True}

    except IntegrityError:
        with engine.connect() as conn:
            existing = conn.execute(
                select(queue.c.digest).where(queue.c.request_id == rid)
            ).scalar_one_or_none()

        if existing is None:
            raise

        if existing != digest:
            raise ValueError("REQUEST_ID_CONFLICT")

        return {"request_id": rid, "created": False}

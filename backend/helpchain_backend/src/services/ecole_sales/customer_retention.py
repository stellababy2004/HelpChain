"""Disabled-by-default customer retention worker."""

import os
from datetime import UTC, datetime, timezone

from sqlalchemy import func, select

from .customer_queue import purge_expired, queue


def run_retention(engine, *, execute=False):
    if engine.dialect.name not in ("sqlite", "postgresql"):
        raise ValueError("UNSUPPORTED_DATABASE")

    now = datetime.now(UTC)

    if execute is not True:
        with engine.connect() as conn:
            count = conn.execute(
                select(func.count())
                .select_from(queue)
                .where(queue.c.retention_until <= now)
            ).scalar_one()

        return {
            "mode": "dry-run",
            "expired": count,
            "deleted": 0,
        }

    if os.environ.get("HC_ECOLE_CUSTOMER_RETENTION_ENABLED") != "true":
        raise ValueError("RETENTION_DISABLED")

    if os.environ.get("HC_ECOLE_CUSTOMER_RETENTION_APPROVED") != "true":
        raise ValueError("RETENTION_NOT_APPROVED")

    result = purge_expired(engine, enabled=True, now=now)

    return {
        "mode": "execute",
        "deleted": result["deleted"],
    }

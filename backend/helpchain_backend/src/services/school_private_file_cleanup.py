"""Conservative orphan detection for private school R2 objects.

This module never deletes unless an explicit caller requests it. It only considers
valid generated keys older than the configured safety window.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from .school_object_storage import validate_private_object_key


def _is_generated_school_key(key: str) -> bool:
    try:
        parts = key.split("/")
        validate_private_object_key(
            structure_id=int(parts[1]),
            lesson_id=int(parts[3]),
            key=key,
        )
    except (IndexError, ValueError):
        return False
    return True


def find_orphaned_objects(
    *,
    client,
    bucket: str,
    known_keys: Iterable[str],
    now: datetime | None = None,
    minimum_age: timedelta = timedelta(hours=24),
) -> list[str]:
    """Return eligible orphan keys; never mutates R2.

    Objects without a valid generated key or a trustworthy LastModified timestamp
    are deliberately skipped. The age window prevents racing a successful upload
    that has not yet committed its metadata.
    """
    if not bucket or minimum_age < timedelta(0):
        raise ValueError("Invalid cleanup configuration")
    known = set(known_keys)
    cutoff = (now or datetime.now(UTC)) - minimum_age
    candidates = []
    for page in client.get_paginator("list_objects_v2").paginate(
        Bucket=bucket, Prefix="schools/"
    ):
        for item in page.get("Contents", []):
            key, modified = item.get("Key"), item.get("LastModified")
            if (
                not isinstance(key, str)
                or key in known
                or not _is_generated_school_key(key)
                or not isinstance(modified, datetime)
            ):
                continue
            modified = (
                modified.replace(tzinfo=UTC) if modified.tzinfo is None else modified
            )
            if modified <= cutoff:
                candidates.append(key)
    return candidates


def delete_orphans(
    *,
    client,
    bucket: str,
    keys: Iterable[str],
    apply: bool = False,
    max_deletes: int = 0,
) -> int:
    """Delete pre-vetted keys only when explicitly enabled; idempotent in R2."""
    keys = list(keys)
    if not apply:
        return 0
    if max_deletes <= 0 or len(keys) > max_deletes:
        raise ValueError("Explicit positive deletion limit is required")
    for key in keys:
        if not _is_generated_school_key(key):
            raise ValueError("Refusing unsafe object key")
    for key in keys:
        client.delete_object(Bucket=bucket, Key=key)
    return len(keys)

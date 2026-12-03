"""Unit tests for dry-run-first orphan cleanup; no real R2 is contacted."""

from datetime import UTC, datetime, timedelta

import pytest

from backend.helpchain_backend.src.services.school_object_storage import (
    private_object_key,
)
from backend.helpchain_backend.src.services.school_private_file_cleanup import (
    delete_orphans,
    find_orphaned_objects,
)


class _Paginator:
    def __init__(self, pages):
        self.pages = pages

    def paginate(self, **kwargs):
        assert kwargs == {"Bucket": "private-school", "Prefix": "schools/"}
        return self.pages


class _MockR2:
    def __init__(self, pages):
        self.pages = pages
        self.deleted = []

    def get_paginator(self, operation):
        assert operation == "list_objects_v2"
        return _Paginator(self.pages)

    def delete_object(self, **kwargs):
        self.deleted.append(kwargs)


def test_orphan_cleanup_is_dry_run_safe_and_skips_young_or_invalid_keys():
    now = datetime(2026, 12, 3, tzinfo=UTC)
    known = private_object_key(
        structure_id=1, lesson_id=1, content_type="application/pdf"
    )
    orphan = private_object_key(structure_id=1, lesson_id=2, content_type="image/png")
    young = private_object_key(structure_id=1, lesson_id=3, content_type="image/jpeg")
    client = _MockR2(
        [
            {
                "Contents": [
                    {"Key": known, "LastModified": now - timedelta(days=2)},
                    {"Key": orphan, "LastModified": now - timedelta(days=2)},
                    {"Key": young, "LastModified": now - timedelta(hours=1)},
                    {
                        "Key": "schools/not-a-generated-key",
                        "LastModified": now - timedelta(days=2),
                    },
                ]
            }
        ]
    )
    candidates = find_orphaned_objects(
        client=client, bucket="private-school", known_keys=[known], now=now
    )
    assert candidates == [orphan]
    assert delete_orphans(client=client, bucket="private-school", keys=candidates) == 0
    assert client.deleted == []


def test_cleanup_requires_explicit_bounded_apply():
    key = private_object_key(
        structure_id=1, lesson_id=2, content_type="application/pdf"
    )
    client = _MockR2([])
    with pytest.raises(ValueError, match="Explicit positive"):
        delete_orphans(client=client, bucket="private-school", keys=[key], apply=True)
    assert (
        delete_orphans(
            client=client,
            bucket="private-school",
            keys=[key],
            apply=True,
            max_deletes=1,
        )
        == 1
    )
    assert client.deleted == [{"Bucket": "private-school", "Key": key}]

"""Fail closed when a verified backup set is stale or mislabeled."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

MAX_AGE = timedelta(hours=36)
CLOCK_SKEW = timedelta(minutes=5)
MANIFEST_DELAY = timedelta(hours=1)
PATTERNS = {
    "main": r"helpchain_prod_(\d{8}T\d{6}Z)\.sql\.gz",
    "school": r"helpchain_school_(\d{8}T\d{6}Z)_(\d+)\.dump",
}


def _utc(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("manifest timestamp must be a string")
    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if timestamp.utcoffset() != timedelta(0):
        raise ValueError("manifest timestamp must be timezone-aware UTC")
    return timestamp


def verify(
    profile: str, backup: Path, checksum: Path, manifest: Path, now: datetime
) -> None:
    match = re.fullmatch(PATTERNS[profile], backup.name)
    if not match:
        raise ValueError("incorrect backup filename for profile")
    started = datetime.strptime(match[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    if started > now + CLOCK_SKEW or now - started > MAX_AGE:
        raise ValueError("backup timestamp is stale or in the future")

    meta = json.loads(manifest.read_text(encoding="utf-8"))
    if not isinstance(meta, dict):
        raise ValueError("invalid manifest structure")
    if profile == "main":
        if meta.get("backup_file") != backup.name:
            raise ValueError("manifest backup filename mismatch")
        generated = _utc(meta["generated_at_utc"])
    else:
        if (
            meta.get("archive") != backup.name
            or meta.get("source") != "helpchain-school-pilot"
            or str(meta.get("run_id")) != match[2]
        ):
            raise ValueError("school manifest identity mismatch")
        generated = _utc(meta["created_utc"])
        with backup.open("rb") as stream:
            if stream.read(5) != b"PGDMP":
                raise ValueError("invalid school PostgreSQL custom archive")

    if (
        generated < started - CLOCK_SKEW
        or generated > started + MANIFEST_DELAY
        or generated > now + CLOCK_SKEW
        or now - generated > MAX_AGE
    ):
        raise ValueError("manifest timestamp inconsistent, stale or future")

    fields = checksum.read_text(encoding="utf-8").split()
    if (
        len(fields) != 2
        or not re.fullmatch(r"[a-fA-F0-9]{64}", fields[0])
        or fields[1] not in (backup.name, "*" + backup.name)
    ):
        raise ValueError("checksum sidecar does not identify this archive")
    digest = hashlib.sha256()
    with backup.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != fields[0].lower():
        raise ValueError("backup checksum mismatch")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=PATTERNS, required=True)
    for name in ("backup", "checksum", "manifest"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        verify(
            args.profile,
            args.backup,
            args.checksum,
            args.manifest,
            datetime.now(timezone.utc),
        )
    except (OSError, ValueError, KeyError, TypeError):
        print(f"::error::{args.profile} backup freshness/integrity FAILED")
        return 1
    print(f"{args.profile} backup freshness/integrity PASS (max age 36h)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

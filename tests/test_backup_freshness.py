from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from scripts.validate_backup_freshness import verify

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)


def backup_set(tmp_path, profile, *, age=20, change=None):
    stamp = NOW - timedelta(hours=age)
    tag = stamp.strftime("%Y%m%dT%H%M%SZ")
    if profile == "main":
        name = f"helpchain_prod_{tag}.sql.gz"
        body = b"synthetic test data only"
        meta = {"backup_file": name, "generated_at_utc": stamp.isoformat()}
        date_field = "generated_at_utc"
    else:
        name = f"helpchain_school_{tag}_12345.dump"
        body = b"PGDMP synthetic test data only"
        meta = {
            "archive": name,
            "created_utc": stamp.isoformat(),
            "run_id": "12345",
            "source": "helpchain-school-pilot",
        }
        date_field = "created_utc"
    archive = tmp_path / name
    archive.write_bytes(body)
    checksum = tmp_path / (name + ".sha256")
    checksum.write_text(hashlib.sha256(body).hexdigest() + "  " + name)
    manifest = tmp_path / (name + ".manifest.json")
    if change == "wrong_name":
        meta["backup_file" if profile == "main" else "archive"] = "elsewhere"
    elif change == "timezone":
        meta[date_field] = stamp.replace(tzinfo=None).isoformat()
    elif change == "invalid_time":
        meta[date_field] = "not-a-date"
    elif change == "null_time":
        meta[date_field] = None
    elif change == "delay":
        meta[date_field] = (stamp + timedelta(hours=2)).isoformat()
    elif change == "wrong_source":
        meta["source"] = "wrong-project"
    elif change == "wrong_run":
        meta["run_id"] = "99999"
    elif change == "corrupt":
        archive.write_bytes(body + b" altered")
    elif change == "bad_checksum_filename":
        checksum.write_text(hashlib.sha256(body).hexdigest() + "  other.dump")
    manifest.write_text(json.dumps(meta))
    return archive, checksum, manifest


@pytest.mark.parametrize("profile", ["main", "school"])
@pytest.mark.parametrize("age", [0, 20, 36])
def test_fresh_valid_set(tmp_path, profile, age):
    verify(profile, *backup_set(tmp_path, profile, age=age), NOW)


@pytest.mark.parametrize("profile", ["main", "school"])
@pytest.mark.parametrize("age", [37, 28 * 24, -1])
def test_reject_stale_or_future(tmp_path, profile, age):
    with pytest.raises(ValueError):
        verify(profile, *backup_set(tmp_path, profile, age=age), NOW)


@pytest.mark.parametrize("profile", ["main", "school"])
@pytest.mark.parametrize(
    "change",
    [
        "wrong_name",
        "timezone",
        "invalid_time",
        "null_time",
        "delay",
        "corrupt",
        "bad_checksum_filename",
    ],
)
def test_reject_inconsistent_set(tmp_path, profile, change):
    with pytest.raises(ValueError):
        verify(profile, *backup_set(tmp_path, profile, change=change), NOW)


@pytest.mark.parametrize("change", ["wrong_source", "wrong_run"])
def test_reject_wrong_school_identity(tmp_path, change):
    with pytest.raises(ValueError):
        verify("school", *backup_set(tmp_path, "school", change=change), NOW)


def test_timestamp_cannot_be_refreshed_by_metadata(tmp_path):
    with pytest.raises(ValueError):
        verify("main", *backup_set(tmp_path, "main", age=28 * 24, change="delay"), NOW)


def test_wrong_profile_rejected(tmp_path):
    with pytest.raises(ValueError):
        verify("school", *backup_set(tmp_path, "main"), NOW)

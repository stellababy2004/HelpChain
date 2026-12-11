"""Retry and stale-lease recovery without contacting Cloudflare."""

from datetime import UTC, datetime, timedelta
from backend.models import Structure
from backend.extensions import db
from backend.helpchain_backend.src.models.school_file_deletion import SchoolFileDeletion
from backend.helpchain_backend.src.services import school_file_deletions as worker
from backend.helpchain_backend.src.services.school_object_storage import (
    private_object_key,
)


def test_worker_retries_then_completes(session, monkeypatch):
    school = Structure(name="Cleanup test", slug="cleanup-test")
    session.add(school)
    session.flush()
    job = SchoolFileDeletion(
        structure_id=school.id,
        lesson_id=42,
        object_key=private_object_key(
            structure_id=school.id, lesson_id=42, content_type="application/pdf"
        ),
    )
    session.add(job)
    session.commit()
    calls = []

    def fail_once(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            raise OSError("Temporary storage outage")

    monkeypatch.setattr(worker, "delete_private", fail_once)
    first = worker.process_school_file_deletions()
    assert first["retried"] == 1
    assert job.status == "retry"
    assert job.attempts == 1
    assert worker.process_school_file_deletions()["scanned"] == 0
    job.next_attempt_at = datetime.now(UTC) - timedelta(minutes=1)
    session.commit()
    second = worker.process_school_file_deletions()
    assert second["deleted"] == 1
    assert job.status == "done"
    assert job.attempts == 2
    assert len(calls) == 2
    assert worker.process_school_file_deletions()["scanned"] == 0


def test_worker_recovers_expired_processing_lease(session, monkeypatch):
    school = Structure(name="Lease test", slug="lease-test")
    session.add(school)
    session.flush()
    job = SchoolFileDeletion(
        structure_id=school.id,
        lesson_id=12,
        object_key=private_object_key(
            structure_id=school.id, lesson_id=12, content_type="application/pdf"
        ),
        status="processing",
        attempts=1,
        next_attempt_at=datetime.now(UTC) - timedelta(minutes=30),
    )
    session.add(job)
    session.commit()
    monkeypatch.setattr(worker, "delete_private", lambda **kwargs: None)
    assert worker.process_school_file_deletions()["deleted"] == 1
    assert job.status == "done"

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


def test_cleanup_scoped_to_one_school_and_lesson(session, monkeypatch):
    from backend.helpchain_backend.src.models.school_file_deletion import (
        SchoolFileDeletion,
    )

    own = Structure(name="Scoped cleanup one", slug="scoped-cleanup-one")
    other = Structure(name="Scoped cleanup two", slug="scoped-cleanup-two")
    session.add_all([own, other])
    session.flush()
    own_job = SchoolFileDeletion(
        structure_id=own.id,
        lesson_id=42,
        object_key=private_object_key(
            structure_id=own.id, lesson_id=42, content_type="application/pdf"
        ),
    )
    other_job = SchoolFileDeletion(
        structure_id=other.id,
        lesson_id=43,
        object_key=private_object_key(
            structure_id=other.id, lesson_id=43, content_type="application/pdf"
        ),
    )
    session.add_all([own_job, other_job])
    session.commit()
    touched = []
    monkeypatch.setattr(
        worker, "delete_private", lambda **kwargs: touched.append(kwargs)
    )
    stats = worker.process_school_file_deletions(structure_id=own.id, lesson_id=42)
    assert stats == {"scanned": 1, "deleted": 1, "retried": 0}
    assert touched[0]["structure_id"] == own.id
    assert own_job.status == "done"
    assert other_job.status == "pending"


def test_cleanup_scope_requires_tenant(session):
    import pytest

    with pytest.raises(ValueError, match="structure_id"):
        worker.process_school_file_deletions(lesson_id=42)

"""Manual school cleanup is read-only unless explicitly authorized."""

from datetime import UTC, datetime, timedelta

from backend.extensions import db
from backend.models import Structure
from backend.helpchain_backend.src.models.school_file_deletion import SchoolFileDeletion


def test_cleanup_refuses_non_school_runtime(app, monkeypatch):
    monkeypatch.delenv("HC_ECOLE_STAGING", raising=False)
    monkeypatch.delenv("SCHOOL_FILE_CLEANUP_ENABLED", raising=False)
    result = app.test_cli_runner().invoke(args=["school-files.cleanup"])
    assert result.exit_code != 0
    assert "disabled outside explicitly approved school runtime" in str(
        result.exception
    )


def test_cleanup_dry_run_does_not_call_delete(app, session, monkeypatch):
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.delenv("SCHOOL_FILE_CLEANUP_ENABLED", raising=False)
    school = Structure(name="Dry run school", slug="dry-run-school")
    session.add(school)
    session.flush()
    session.add(
        SchoolFileDeletion(
            structure_id=school.id,
            lesson_id=42,
            object_key="school/dry-run/lesson-42.pdf",
            status="pending",
            attempts=0,
            next_attempt_at=datetime.now(UTC) - timedelta(minutes=1),
            created_at=datetime.now(UTC),
        )
    )
    session.commit()
    from backend.helpchain_backend.src.services import school_file_deletions

    monkeypatch.setattr(
        school_file_deletions,
        "delete_private",
        lambda **kw: (_ for _ in ()).throw(AssertionError("R2 touched")),
    )
    result = app.test_cli_runner().invoke(args=["school-files.cleanup"])
    assert result.exit_code == 0, str(result.exception)
    assert "DRY RUN: 1 eligible deletion job(s); no objects deleted" in result.output
    assert SchoolFileDeletion.query.filter_by(status="pending").count() == 1


def test_cleanup_apply_requires_explicit_confirmation(app, monkeypatch):
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.setenv("SCHOOL_FILE_CLEANUP_ENABLED", "true")
    result = app.test_cli_runner().invoke(args=["school-files.cleanup", "--apply"])
    assert result.exit_code != 0
    assert "Deletion requires" in str(result.exception)


def test_cleanup_apply_requires_enabled_flag(app, monkeypatch):
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.delenv("SCHOOL_FILE_CLEANUP_ENABLED", raising=False)
    result = app.test_cli_runner().invoke(
        args=["school-files.cleanup", "--apply", "--confirm-delete"]
    )
    assert result.exit_code != 0
    assert "Deletion requires" in str(result.exception)

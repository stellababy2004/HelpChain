"""Manual parent retention command safeguards."""

from datetime import timedelta

from backend.models import Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import ParentContact


def test_retention_cli_guards(app, session, monkeypatch):
    school = Structure(name="CLI school", slug="retention-cli")
    session.add(school)
    session.flush()
    sid = school.id
    now = utc_now()
    for i in range(2):
        session.add(
            ParentContact(
                structure_id=sid,
                email=f"cli-{i}@test.local",
                is_active=False,
                deleted_at=now - timedelta(days=40),
                retention_until=now - timedelta(days=1),
            )
        )
    session.commit()
    runner = app.test_cli_runner()
    args = ["school-parents.retention", "--structure-id", str(sid)]
    monkeypatch.delenv("HC_ECOLE_STAGING", raising=False)
    monkeypatch.delenv("SCHOOL_PARENT_RETENTION_ENABLED", raising=False)
    assert runner.invoke(args=args).exit_code != 0
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    result = runner.invoke(args=args)
    assert result.exit_code == 0
    assert "DRY RUN: 2" in result.output
    assert runner.invoke(args=args + ["--apply", "--confirm-delete"]).exit_code != 0
    monkeypatch.setenv("SCHOOL_PARENT_RETENTION_ENABLED", "true")
    assert runner.invoke(args=args + ["--apply"]).exit_code != 0
    assert (
        runner.invoke(
            args=args + ["--apply", "--confirm-delete", "--max-deletes", "1"]
        ).exit_code
        != 0
    )
    assert ParentContact.query.filter_by(structure_id=sid).count() == 2
    assert runner.invoke(args=args + ["--apply", "--confirm-delete"]).exit_code == 0
    assert ParentContact.query.filter_by(structure_id=sid).count() == 0

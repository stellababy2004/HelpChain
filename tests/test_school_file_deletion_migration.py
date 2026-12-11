"""Verify school deletion outbox migration without connecting to any live database."""

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text


def test_outbox_migration_round_trip(monkeypatch):
    from importlib import import_module

    migration = import_module(
        "migrations.versions.20261211_1200_school_file_deletion_outbox"
    )
    script = ScriptDirectory("migrations")
    assert script.get_revision(migration.revision).down_revision == "20261208_1300"
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE structures (id INTEGER PRIMARY KEY)"))
        operations = Operations(MigrationContext.configure(conn))
        monkeypatch.setattr(migration, "op", operations)
        migration.upgrade()
        columns = {
            col["name"] for col in inspect(conn).get_columns("school_file_deletions")
        }
        assert {
            "structure_id",
            "lesson_id",
            "object_key",
            "status",
            "attempts",
            "next_attempt_at",
        } <= columns
        assert inspect(conn).has_table("school_file_deletions")
        migration.downgrade()
        assert not inspect(conn).has_table("school_file_deletions")
    engine.dispose()

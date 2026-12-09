"""Offline SQLite migration round-trip; never connects to production."""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_annotation_migration_round_trip():
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations/versions/20261208_1200_school_lesson_annotations.py"
    )
    spec = importlib.util.spec_from_file_location("school_annotation_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "20261207_1200"
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for name in ("structures", "parent_contacts", "school_private_lesson_files"):
            conn.execute(sa.text(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY)"))
        ctx = MigrationContext.configure(conn)
        op = Operations(ctx)
        old = migration.op
        migration.op = op
        try:
            migration.upgrade()
            columns = {
                c["name"]
                for c in sa.inspect(conn).get_columns("school_lesson_annotations")
            }
            assert {
                "id",
                "structure_id",
                "lesson_file_id",
                "parent_contact_id",
                "strokes_json",
                "updated_at",
            } <= columns
            migration.downgrade()
            assert not sa.inspect(conn).has_table("school_lesson_annotations")
        finally:
            migration.op = old

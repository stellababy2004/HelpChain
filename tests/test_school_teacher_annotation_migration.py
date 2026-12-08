"""Teacher annotation migration on isolated in-memory SQLite."""

import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_teacher_annotation_migration_round_trip():
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations/versions/20261208_1300_school_teacher_lesson_annotations.py"
    )
    spec = importlib.util.spec_from_file_location("teacher_annotation_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "20261208_1200"
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        for name in ("structures", "school_teachers", "school_private_lesson_files"):
            conn.execute(sa.text(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY)"))
        old = migration.op
        migration.op = Operations(MigrationContext.configure(conn))
        try:
            migration.upgrade()
            assert sa.inspect(conn).has_table("school_teacher_lesson_annotations")
            migration.downgrade()
            assert not sa.inspect(conn).has_table("school_teacher_lesson_annotations")
        finally:
            migration.op = old

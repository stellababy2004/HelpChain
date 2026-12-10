"""Isolated PostgreSQL 18 migration drill; explicit opt-in via env var."""

import importlib.util
import os
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_postgres_annotation_round_trip():
    url = os.getenv("HC_ISOLATED_POSTGRES_TEST_URL")
    if not url:
        pytest.skip("isolated PostgreSQL URL not set")
    assert "127.0.0.1:55439/" in url, "Refuse non-isolated database"
    engine = sa.create_engine(url)
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations/versions/20261208_1200_school_lesson_annotations.py"
    )
    spec = importlib.util.spec_from_file_location("annotation_pg_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as conn:
        for name in ("structures", "parent_contacts", "school_private_lesson_files"):
            conn.execute(sa.text(f"CREATE TABLE {name} (id INTEGER PRIMARY KEY)"))
        old = migration.op
        migration.op = Operations(MigrationContext.configure(conn))
        try:
            migration.upgrade()
            assert sa.inspect(conn).has_table("school_lesson_annotations")
            conn.execute(sa.text("INSERT INTO structures(id) VALUES (1)"))
            conn.execute(sa.text("INSERT INTO parent_contacts(id) VALUES (1)"))
            conn.execute(
                sa.text("INSERT INTO school_private_lesson_files(id) VALUES (1)")
            )
            conn.execute(
                sa.text("""INSERT INTO school_lesson_annotations
                (structure_id, parent_contact_id, lesson_file_id, strokes_json, updated_at)
                VALUES (1,1,1,:payload,CURRENT_TIMESTAMP)"""),
                {"payload": '{"version":1,"strokes":{}}'},
            )
            assert (
                conn.execute(
                    sa.text("SELECT count(*) FROM school_lesson_annotations")
                ).scalar_one()
                == 1
            )
            migration.downgrade()
            assert not sa.inspect(conn).has_table("school_lesson_annotations")
        finally:
            migration.op = old
    engine.dispose()

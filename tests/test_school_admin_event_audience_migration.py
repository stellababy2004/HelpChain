"""SQLite migration smoke test; no production database access."""

import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_admin_event_audience_upgrade_downgrade(tmp_path, monkeypatch):
    path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "20261207_1200_school_event_audiences.py"
    )
    spec = importlib.util.spec_from_file_location(
        "admin_event_audience_migration", path
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'audiences.sqlite'}")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE structures (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql(
            "CREATE TABLE school_classes (id INTEGER PRIMARY KEY, structure_id INTEGER NOT NULL, UNIQUE(structure_id,id))"
        )
        conn.exec_driver_sql(
            "CREATE TABLE school_events (id INTEGER PRIMARY KEY, structure_id INTEGER NOT NULL, title VARCHAR(200))"
        )
        context = MigrationContext.configure(conn)
        operations = Operations(context)
        for name in (
            "batch_alter_table",
            "create_table",
            "create_index",
            "drop_index",
            "drop_table",
        ):
            monkeypatch.setattr(migration.op, name, getattr(operations, name))
        migration.upgrade()
        assert "audience_scope" in {
            col["name"] for col in sa.inspect(conn).get_columns("school_events")
        }
        assert "school_event_classes" in sa.inspect(conn).get_table_names()
        conn.exec_driver_sql("INSERT INTO structures VALUES (1), (2)")
        conn.exec_driver_sql("INSERT INTO school_classes VALUES (10,1), (20,2)")
        conn.exec_driver_sql(
            "INSERT INTO school_events (id,structure_id,title,audience_scope) VALUES (100,1,'School','school')"
        )
        conn.exec_driver_sql(
            "INSERT INTO school_event_classes (structure_id,event_id,class_id) VALUES (1,100,10)"
        )
        with pytest.raises(sa.exc.IntegrityError):
            with conn.begin_nested():
                conn.exec_driver_sql(
                    "INSERT INTO school_event_classes (structure_id,event_id,class_id) VALUES (1,100,20)"
                )
        migration.downgrade()
        assert "school_event_classes" not in sa.inspect(conn).get_table_names()
        assert "audience_scope" not in {
            col["name"] for col in sa.inspect(conn).get_columns("school_events")
        }

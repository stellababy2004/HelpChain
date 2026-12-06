"""SQLite upgrade/downgrade smoke test for the new class-event migration."""
import importlib.util
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


@pytest.mark.parametrize("class_unique_exists", [True, False])
def test_teacher_event_migration_sqlite_upgrade_downgrade(tmp_path, monkeypatch, class_unique_exists):
    path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "20261205_1200_school_teacher_class_events.py"
    spec = importlib.util.spec_from_file_location("school_teacher_event_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = sa.create_engine(f"sqlite:///{tmp_path / 'events.sqlite'}")
    with engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA foreign_keys=ON")
        conn.exec_driver_sql("CREATE TABLE structures (id INTEGER PRIMARY KEY)")
        conn.exec_driver_sql(
            "CREATE TABLE school_classes (id INTEGER PRIMARY KEY, structure_id INTEGER NOT NULL"
            + (", UNIQUE(structure_id,id)" if class_unique_exists else "") + ")"
        )
        conn.exec_driver_sql("CREATE TABLE school_teachers (id INTEGER PRIMARY KEY, structure_id INTEGER NOT NULL, UNIQUE(structure_id,id))")
        conn.exec_driver_sql("INSERT INTO structures VALUES (1), (2)")
        conn.exec_driver_sql("INSERT INTO school_classes VALUES (10,1), (20,2)")
        conn.exec_driver_sql("INSERT INTO school_teachers VALUES (100,1), (200,2)")
        context = MigrationContext.configure(conn)
        operations = Operations(context)
        monkeypatch.setattr(migration.op, "get_bind", lambda: conn)
        monkeypatch.setattr(migration.op, "batch_alter_table", operations.batch_alter_table)
        monkeypatch.setattr(migration.op, "create_unique_constraint", operations.create_unique_constraint)
        monkeypatch.setattr(migration.op, "create_table", operations.create_table)
        monkeypatch.setattr(migration.op, "create_index", operations.create_index)
        monkeypatch.setattr(migration.op, "drop_index", operations.drop_index)
        monkeypatch.setattr(migration.op, "drop_table", operations.drop_table)
        migration.upgrade()
        assert ("structure_id", "id") in {
            tuple(item["column_names"])
            for item in sa.inspect(conn).get_unique_constraints("school_classes")
        }
        assert "school_teacher_class_events" in sa.inspect(conn).get_table_names()
        insert = sa.text(
            "INSERT INTO school_teacher_class_events "
            "(structure_id,class_id,created_by_teacher_id,title,kind,starts_at,created_at) "
            "VALUES (:sid,:cid,:tid,'Exam','exam','2026-12-10','2026-12-05')"
        )
        conn.execute(insert, {"sid": 1, "cid": 10, "tid": 100})
        for params in ({"sid": 1, "cid": 20, "tid": 100}, {"sid": 1, "cid": 10, "tid": 200}):
            with pytest.raises(sa.exc.IntegrityError):
                with conn.begin_nested():
                    conn.execute(insert, params)
        migration.downgrade()
        assert "school_teacher_class_events" not in sa.inspect(conn).get_table_names()

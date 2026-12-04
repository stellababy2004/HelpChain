"""Run only teacher migrations on an in-memory SQLite fixture. Never connect to Neon."""
import importlib.util
from pathlib import Path
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

root = Path(__file__).resolve().parents[1]
engine = sa.create_engine("sqlite+pysqlite:///:memory:")
with engine.begin() as conn:
    conn.exec_driver_sql("PRAGMA foreign_keys=ON")
    conn.exec_driver_sql("CREATE TABLE structures (id INTEGER PRIMARY KEY)")
    conn.exec_driver_sql("CREATE TABLE admin_users (id INTEGER PRIMARY KEY)")
    conn.exec_driver_sql("CREATE TABLE school_classes (id INTEGER PRIMARY KEY, structure_id INTEGER NOT NULL REFERENCES structures(id))")
    conn.exec_driver_sql("""CREATE TABLE school_lessons (
        id INTEGER PRIMARY KEY, structure_id INTEGER NOT NULL REFERENCES structures(id),
        class_id INTEGER NOT NULL REFERENCES school_classes(id),
        created_by_admin_id INTEGER NOT NULL REFERENCES admin_users(id),
        subject VARCHAR(120) NOT NULL, title VARCHAR(200) NOT NULL,
        summary TEXT, homework TEXT, lesson_date DATE NOT NULL,
        published_at DATETIME, created_at DATETIME NOT NULL)""")
    conn.exec_driver_sql("INSERT INTO structures(id) VALUES (1)")
    conn.exec_driver_sql("INSERT INTO admin_users(id) VALUES (1)")
    conn.exec_driver_sql("INSERT INTO school_classes(id,structure_id) VALUES (1,1)")
    conn.exec_driver_sql("""INSERT INTO school_lessons(id,structure_id,class_id,created_by_admin_id,subject,title,lesson_date,created_at)
        VALUES (1,1,1,1,'Reading','Existing admin lesson','2026-12-03','2026-12-03')""")
    context = MigrationContext.configure(conn, opts={"render_as_batch": True})
    def migration(name):
        spec = importlib.util.spec_from_file_location(name, root / "migrations" / "versions" / (name + ".py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    modules = [migration(name) for name in (
        "20261203_0900_school_teachers",
        "20261203_1000_school_teacher_access_tokens",
        "20261203_1100_school_teacher_lesson_author",
    )]
    with Operations.context(context):
        for mod in modules:
            mod.upgrade()
        inspect = sa.inspect(conn)
        assert all(t in inspect.get_table_names() for t in (
            "school_teachers", "school_teacher_class_grants", "school_teacher_access_tokens"))
        columns = {c["name"]: c for c in inspect.get_columns("school_lessons")}
        assert columns["created_by_admin_id"]["nullable"]
        assert "created_by_teacher_id" in columns
        assert conn.exec_driver_sql("SELECT created_by_admin_id FROM school_lessons WHERE id=1").scalar() == 1
        conn.exec_driver_sql("INSERT INTO school_teachers(id,structure_id,email,display_name,is_active) VALUES (1,1,'teacher@test.invalid','Test',1)")
        conn.exec_driver_sql("""INSERT INTO school_lessons(id,structure_id,class_id,created_by_teacher_id,subject,title,lesson_date,created_at)
            VALUES (2,1,1,1,'Math','Teacher lesson','2026-12-03','2026-12-03')""")
        try:
            modules[-1].downgrade()
        except RuntimeError as exc:
            assert "teacher-authored" in str(exc)
        else:
            raise AssertionError("Downgrade must reject existing teacher-authored lessons")
        conn.exec_driver_sql("DELETE FROM school_lessons WHERE id=2")
        for mod in reversed(modules):
            mod.downgrade()
        inspect = sa.inspect(conn)
        assert "school_teachers" not in inspect.get_table_names()
        assert "school_teacher_access_tokens" not in inspect.get_table_names()
        columns = {c["name"]: c for c in inspect.get_columns("school_lessons")}
        assert "created_by_teacher_id" not in columns
        assert not columns["created_by_admin_id"]["nullable"]
        assert conn.exec_driver_sql("SELECT title FROM school_lessons WHERE id=1").scalar() == "Existing admin lesson"
print("PASS: teacher migration upgrade/downgrade on isolated SQLite, admin lesson preserved")

"""Isolated SQLite rehearsal for the three new teacher migrations; no Neon access."""
import importlib.util
from pathlib import Path

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


ROOT = Path(__file__).resolve().parents[1] / "migrations" / "versions"
REVISIONS = ("20261203_0900_school_teachers.py",
             "20261203_1000_school_teacher_access_tokens.py",
             "20261203_1100_school_teacher_lesson_author.py")


def load_revision(filename):
    spec = importlib.util.spec_from_file_location("teacher_migration_" + filename[:13], ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_teacher_migrations_upgrade_downgrade_sqlite():
    engine = sa.create_engine("sqlite:///:memory:")
    meta = sa.MetaData()
    sa.Table("structures", meta, sa.Column("id", sa.Integer, primary_key=True))
    sa.Table("admin_users", meta, sa.Column("id", sa.Integer, primary_key=True))
    sa.Table("school_classes", meta, sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("structure_id", sa.Integer, sa.ForeignKey("structures.id"), nullable=False))
    sa.Table("school_lessons", meta,
             sa.Column("id", sa.Integer, primary_key=True),
             sa.Column("structure_id", sa.Integer, sa.ForeignKey("structures.id"), nullable=False),
             sa.Column("class_id", sa.Integer, sa.ForeignKey("school_classes.id"), nullable=False),
             sa.Column("created_by_admin_id", sa.Integer, sa.ForeignKey("admin_users.id"), nullable=False),
             sa.Column("title", sa.String(200), nullable=False))
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO structures (id) VALUES (1)"))
        conn.execute(sa.text("INSERT INTO admin_users (id) VALUES (1)"))
        conn.execute(sa.text("INSERT INTO school_classes (id, structure_id) VALUES (1,1)"))
        conn.execute(sa.text("INSERT INTO school_lessons (id, structure_id, class_id, created_by_admin_id, title) VALUES (1,1,1,1,'Existing lesson')"))
        context = MigrationContext.configure(conn)
        operations = Operations(context)
        modules = [load_revision(filename) for filename in REVISIONS]
        with operations.context(context):
            for module in modules:
                module.upgrade()
            tables = set(sa.inspect(conn).get_table_names())
            assert {"school_teachers", "school_teacher_class_grants",
                    "school_teacher_access_tokens"}.issubset(tables)
            columns = {c["name"] for c in sa.inspect(conn).get_columns("school_lessons")}
            assert "created_by_teacher_id" in columns
            assert conn.execute(sa.text("SELECT title FROM school_lessons WHERE id=1")).scalar() == "Existing lesson"
            for module in reversed(modules):
                module.downgrade()
            tables = set(sa.inspect(conn).get_table_names())
            assert "school_teachers" not in tables
            assert "school_teacher_class_grants" not in tables
            assert "school_teacher_access_tokens" not in tables
            columns = {c["name"] for c in sa.inspect(conn).get_columns("school_lessons")}
            assert "created_by_teacher_id" not in columns
            assert conn.execute(sa.text("SELECT title FROM school_lessons WHERE id=1")).scalar() == "Existing lesson"

"""Compile teacher Alembic upgrade SQL for PostgreSQL, without a database connection."""
import importlib.util
import io
from pathlib import Path
from alembic.migration import MigrationContext
from alembic.operations import Operations

root = Path(__file__).resolve().parents[1]
buffer = io.StringIO()
context = MigrationContext.configure(
    dialect_name="postgresql",
    opts={"as_sql": True, "output_buffer": buffer},
)
for name in (
    "20261203_0900_school_teachers",
    "20261203_1000_school_teacher_access_tokens",
    "20261203_1100_school_teacher_lesson_author",
):
    path = root / "migrations" / "versions" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with Operations.context(context):
        module.upgrade()
sql = buffer.getvalue()
assert "CREATE TABLE school_teachers" in sql
assert "CREATE TABLE school_teacher_class_grants" in sql
assert "CREATE TABLE school_teacher_access_tokens" in sql
assert "ALTER TABLE school_lessons" in sql
assert "created_by_teacher_id" in sql
assert "ck_school_lesson_author_exactly_one" in sql
assert "fk_school_lesson_teacher" in sql
assert "DROP TABLE" not in sql
assert "DROP COLUMN" not in sql
print("PASS: PostgreSQL SQL compilation for all 3 teacher migrations; no destructive DDL")
print("SQL statements:", len([part for part in sql.split(";") if part.strip()]))

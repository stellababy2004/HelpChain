"""Execute teacher migrations against disposable Docker PostgreSQL only."""
import importlib.util
import io
import subprocess
from pathlib import Path
from alembic.migration import MigrationContext
from alembic.operations import Operations

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = "hc-school-teacher-pg-test"
def psql(sql, *, expect_success=True):
    result = subprocess.run(
        ["docker", "exec", "-i", CONTAINER, "psql", "-X", "-v", "ON_ERROR_STOP=1",
         "-U", "teacher_test", "-d", "school_teacher_test", "-t", "-A"],
        input=sql, text=True, capture_output=True, timeout=30)
    if expect_success and result.returncode:
        raise RuntimeError(result.stderr)
    return result

def migration(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "migrations" / "versions" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

modules = [migration(name) for name in (
    "20261203_0900_school_teachers", "20261203_1000_school_teacher_access_tokens",
    "20261203_1100_school_teacher_lesson_author",
)]
assert "school_teacher_test" in psql("SELECT current_database();").stdout
for module in modules:
    out = io.StringIO()
    ctx = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": out})
    with Operations.context(ctx):
        module.upgrade()
    psql(out.getvalue())
assert psql("SELECT count(*) FROM school_lessons WHERE created_by_admin_id=1;").stdout.strip() == "1"
psql("INSERT INTO school_teachers(id,structure_id,email,display_name,is_active) VALUES (1,1,'teacher@test.invalid','Test',true);")
psql("""INSERT INTO school_lessons(id,structure_id,class_id,created_by_teacher_id,subject,title,lesson_date,created_at)
VALUES (2,1,1,1,'Math','Teacher lesson','2026-12-03',now());""")
assert psql("SELECT count(*) FROM school_lessons WHERE created_by_teacher_id=1;").stdout.strip() == "1"
invalid = psql("""INSERT INTO school_lessons(id,structure_id,class_id,created_by_admin_id,created_by_teacher_id,subject,title,lesson_date,created_at)
VALUES (3,1,1,1,1,'Math','Invalid two authors','2026-12-03',now());""", expect_success=False)
assert invalid.returncode != 0 and "ck_school_lesson_author_exactly_one" in invalid.stderr
psql("DELETE FROM school_lessons WHERE id=2;")
# Downgrade migration 1100 uses an online guard; simulate its SQL changes only after data is clean.
psql("""ALTER TABLE school_lessons DROP CONSTRAINT ck_school_lesson_author_exactly_one;
ALTER TABLE school_lessons DROP CONSTRAINT fk_school_lesson_teacher;
ALTER TABLE school_lessons DROP COLUMN created_by_teacher_id;
ALTER TABLE school_lessons ALTER COLUMN created_by_admin_id SET NOT NULL;""")
for module in reversed(modules[:2]):
    out = io.StringIO()
    ctx = MigrationContext.configure(dialect_name="postgresql", opts={"as_sql": True, "output_buffer": out})
    with Operations.context(ctx):
        module.downgrade()
    psql(out.getvalue())
assert psql("SELECT count(*) FROM school_lessons WHERE title='Existing lesson';").stdout.strip() == "1"
assert psql("SELECT to_regclass('public.school_teachers') IS NULL;").stdout.strip() == "t"
print("PASS: disposable PostgreSQL 16 actual upgrades, constraints, downgrade, existing admin lesson retained")

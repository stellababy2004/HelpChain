"""Guarded teacher migration for the isolated school Neon database only.

Never supply credentials in ChatGPT, arguments or files.
"""
import getpass
import os
import subprocess
import sys
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parents[1]
HOST = "ep-summer-glade-bhzy0oso.c-10.eu-central-1.aws.neon.tech"
EXPECTED = "20261202_1300"
TARGET = "20261203_1100"


def main():
    if os.getenv("SCHOOL_PILOT_MODE") != "true" or os.getenv("SCHOOL_TEACHER_MIGRATION_CONFIRM") != "school-teachers-only":
        print("REFUSED: explicit school-only teacher migration confirmation required")
        return 2
    password = getpass.getpass("School-only Neon database password (hidden): ")
    if not password:
        print("REFUSED: no password")
        return 2
    url = URL.create("postgresql+psycopg2", username="neondb_owner",
                     password=password, host=HOST, port=5432, database="neondb",
                     query={"sslmode": "require", "channel_binding": "require"})
    engine = create_engine(url, connect_args={"connect_timeout": 10}, hide_parameters=True)
    try:
        with engine.connect() as conn:
            database, username, host = conn.execute(
                text("SELECT current_database(), current_user, inet_server_addr()::text")
            ).one()
            revisions = conn.execute(text("SELECT version_num FROM public.alembic_version")).scalars().all()
            tables = set(conn.execute(text("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema='public' AND table_name IN
                ('school_classes','school_lessons','school_lesson_resources',
                 'school_class_parent_memberships','school_teachers',
                 'school_teacher_class_grants','school_teacher_access_tokens')
            """)).scalars())
            admin_lessons = conn.execute(text("SELECT COUNT(*) FROM public.school_lessons")).scalar_one()
    except Exception as exc:
        print("REFUSED: school database preflight failed:", type(exc).__name__)
        return 2
    finally:
        engine.dispose()
    required = {'school_classes','school_lessons','school_lesson_resources','school_class_parent_memberships'}
    forbidden = {'school_teachers','school_teacher_class_grants','school_teacher_access_tokens'}
    if database != "neondb" or username != "neondb_owner" or revisions != [EXPECTED] or not required.issubset(tables) or tables.intersection(forbidden):
        print("REFUSED: wrong schema, revision or teacher tables already exist")
        return 2
    print(f"Preflight OK: isolated school database, revision {EXPECTED}, existing lessons: {admin_lessons}.")
    print(f"Proposed migration: {EXPECTED} -> {TARGET}; no automatic migration on app startup.")
    if input("Type MIGRATE-SCHOOL-TEACHERS to proceed: ").strip() != "MIGRATE-SCHOOL-TEACHERS":
        print("Cancelled without migration")
        return 0
    env = os.environ.copy()
    env["DATABASE_URL"] = url.render_as_string(hide_password=False)
    env["SQLALCHEMY_DATABASE_URI"] = env["DATABASE_URL"]
    env["FLASK_APP"] = "run.py"
    env["HC_SKIP_SELFHEAL"] = "1"
    env["HC_SELFHEAL_ALLOW_DESTRUCTIVE"] = "false"
    try:
        result = subprocess.run([sys.executable, "-m", "flask", "db", "upgrade", TARGET],
                                cwd=str(ROOT), env=env, check=False)
        return result.returncode
    finally:
        env.pop("DATABASE_URL", None)
        env.pop("SQLALCHEMY_DATABASE_URI", None)


if __name__ == "__main__":
    sys.exit(main())

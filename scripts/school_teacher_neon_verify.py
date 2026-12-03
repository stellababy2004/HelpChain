"""Read-only post-migration verification for isolated school Neon."""
import getpass
import os
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

HOST = "ep-summer-glade-bhzy0oso.c-10.eu-central-1.aws.neon.tech"
TARGET = "20261203_1100"


def main():
    if os.getenv("SCHOOL_PILOT_MODE") != "true":
        print("REFUSED: school-only mode required")
        return 2
    password = getpass.getpass("School Neon password (hidden): ")
    if not password:
        return 2
    url = URL.create("postgresql+psycopg2", username="neondb_owner", password=password,
                     host=HOST, port=5432, database="neondb",
                     query={"sslmode": "require", "channel_binding": "require"})
    engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 10})
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            database, username = conn.execute(text("SELECT current_database(), current_user")).one()
            revision = conn.execute(text("SELECT version_num FROM public.alembic_version")).scalar_one()
            tables = set(conn.execute(text("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema='public' AND table_name IN
                ('school_teachers','school_teacher_class_grants','school_teacher_access_tokens')
            """)).scalars())
            columns = set(conn.execute(text("""
                SELECT column_name FROM information_schema.columns
                WHERE table_schema='public' AND table_name='school_lessons'
                AND column_name IN ('created_by_admin_id','created_by_teacher_id')
            """)).scalars())
            lessons = conn.execute(text("SELECT COUNT(*) FROM public.school_lessons")).scalar_one()
            admin_lessons = conn.execute(text("""
                SELECT COUNT(*) FROM public.school_lessons
                WHERE created_by_admin_id IS NOT NULL AND created_by_teacher_id IS NULL
            """)).scalar_one()
            constraints = set(conn.execute(text("""
                SELECT conname FROM pg_constraint
                WHERE conrelid='public.school_lessons'::regclass
                AND conname IN ('ck_school_lesson_author_exactly_one','fk_school_lesson_teacher')
            """)).scalars())
    except Exception as exc:
        print("POST-MIGRATION VERIFICATION FAILED:", type(exc).__name__)
        return 2
    finally:
        engine.dispose()
    expected_tables = {'school_teachers','school_teacher_class_grants','school_teacher_access_tokens'}
    expected_constraints = {'ck_school_lesson_author_exactly_one','fk_school_lesson_teacher'}
    ok = (database, username, revision) == ("neondb","neondb_owner",TARGET)
    ok = ok and tables == expected_tables and columns == {'created_by_admin_id','created_by_teacher_id'}
    ok = ok and constraints == expected_constraints and lessons >= 1 and admin_lessons >= 1
    print("School revision:", revision)
    print("Teacher tables:", ", ".join(sorted(tables)))
    print("Existing lessons:", lessons, "| admin-authored preserved:", admin_lessons)
    print("Author constraints:", ", ".join(sorted(constraints)))
    print("READ-ONLY POST-MIGRATION:", "PASS" if ok else "FAILED")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

"""Read-only school Neon schema preflight; never migrates or prints secrets."""
import getpass
import os
import sys
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

HOST = "ep-summer-glade-bhzy0oso.c-10.eu-central-1.aws.neon.tech"
EXPECTED = "20261202_1300"


def main():
    if os.getenv("SCHOOL_PILOT_MODE") != "true":
        print("REFUSED: school-only mode required")
        return 2
    password = getpass.getpass("School Neon password (hidden; never paste into chat): ")
    if not password:
        return 2
    url = URL.create("postgresql+psycopg2", username="neondb_owner",
                     password=password, host=HOST, port=5432, database="neondb",
                     query={"sslmode": "require", "channel_binding": "require"})
    engine = create_engine(url, hide_parameters=True, connect_args={"connect_timeout": 10})
    try:
        with engine.connect() as conn:
            conn.execute(text("SET TRANSACTION READ ONLY"))
            database, username = conn.execute(text("SELECT current_database(), current_user")).one()
            revisions = conn.execute(text("SELECT version_num FROM public.alembic_version")).scalars().all()
            tables = set(conn.execute(text("""
                SELECT table_name FROM information_schema.tables
                WHERE table_schema='public' AND table_name IN
                ('school_classes','school_lessons','school_lesson_resources',
                 'school_class_parent_memberships','school_teachers',
                 'school_teacher_class_grants','school_teacher_access_tokens')
            """)).scalars())
            lessons = conn.execute(text("SELECT COUNT(*) FROM public.school_lessons")).scalar_one()
    except Exception as exc:
        print("PREFLIGHT FAILED:", type(exc).__name__)
        return 2
    finally:
        engine.dispose()
    required = {'school_classes','school_lessons','school_lesson_resources','school_class_parent_memberships'}
    teacher_tables = {'school_teachers','school_teacher_class_grants','school_teacher_access_tokens'}
    ok = database == "neondb" and username == "neondb_owner" and revisions == [EXPECTED] and required.issubset(tables) and not tables.intersection(teacher_tables)
    print("School database revision:", ", ".join(revisions))
    print("Existing school lessons:", lessons)
    print("Teacher tables already present:", bool(tables.intersection(teacher_tables)))
    print("READ-ONLY PREFLIGHT:", "PASS" if ok else "REFUSED: unexpected school schema")
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main())

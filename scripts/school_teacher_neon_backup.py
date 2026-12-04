"""Create a verified local pg_dump backup of school-only Neon, without changing DB."""
import getpass
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

HOST = "ep-summer-glade-bhzy0oso.c-10.eu-central-1.aws.neon.tech"
EXPECTED = "20261202_1300"
BACKUP_DIR = Path.home() / "Documents" / "HelpChain-School-Backups"


def main():
    if os.getenv("SCHOOL_PILOT_MODE") != "true":
        print("REFUSED: SCHOOL_PILOT_MODE=true required")
        return 2
    password = getpass.getpass("School-only Neon password (hidden): ")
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
            lesson_count = conn.execute(text("SELECT COUNT(*) FROM public.school_lessons")).scalar_one()
    except Exception as exc:
        print("REFUSED: preflight failed:", type(exc).__name__)
        return 2
    finally:
        engine.dispose()
    if (database, username, revision) != ("neondb", "neondb_owner", EXPECTED):
        print("REFUSED: unexpected database or revision")
        return 2
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    name = "school-neon-before-teachers-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + ".dump"
    target = BACKUP_DIR / name
    # Password passes only through stdin, not command line, logs or backup filename.
    cmd = ["docker", "run", "--rm", "-i", "postgres:18-alpine",
           "sh", "-c",
           'IFS= read -r PGPASSWORD; export PGPASSWORD; exec pg_dump --host="$1" --port=5432 --username=neondb_owner --dbname=neondb --sslmode=require --format=custom --no-owner --no-acl', "sh", HOST]
    # pg_dump uses PGSSLMODE rather than a --sslmode CLI option.
    cmd[7] = 'IFS= read -r PGPASSWORD; export PGPASSWORD PGSSLMODE=require; exec pg_dump --host="$1" --port=5432 --username=neondb_owner --dbname=neondb --format=custom --no-owner --no-acl'
    print("School-only backup in progress; existing lessons:", lesson_count)
    try:
        with target.open("xb") as out:
            result = subprocess.run(cmd, input=(password + "\n").encode(), stdout=out,
                                    stderr=subprocess.PIPE, timeout=180, check=False)
        if result.returncode:
            print("Backup failed:", result.stderr.decode(errors="replace")[-600:])
            target.unlink(missing_ok=True)
            return 2
        if target.stat().st_size < 1024:
            print("REFUSED: suspiciously small backup")
            target.unlink(missing_ok=True)
            return 2
        with target.open("rb") as dump:
            check = subprocess.run(["docker", "run", "--rm", "-i", "postgres:18-alpine",
                                    "pg_restore", "--list"], stdin=dump, stdout=subprocess.PIPE,
                                   stderr=subprocess.PIPE, timeout=90, check=False)
        if check.returncode or b"alembic_version" not in check.stdout or b"school_lessons" not in check.stdout:
            print("REFUSED: backup archive verification failed")
            target.unlink(missing_ok=True)
            return 2
        print("VERIFIED SCHOOL BACKUP:", str(target))
        print("Size (bytes):", target.stat().st_size)
        print("Archive listing includes school_lessons and alembic_version.")
        return 0
    except Exception as exc:
        target.unlink(missing_ok=True)
        print("Backup error:", type(exc).__name__)
        return 2


if __name__ == "__main__":
    sys.exit(main())

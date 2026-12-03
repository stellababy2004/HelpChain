"""Manual, dry-run-first cleanup of orphaned private school R2 objects.

This utility is intentionally not scheduled. It never prints credentials, signed
URLs, or object keys. Deletion requires three explicit command-line safeguards.
"""

from __future__ import annotations

import argparse
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.helpchain_backend.src.services.school_object_storage import _storage_client
from backend.helpchain_backend.src.services.school_private_file_cleanup import (
    delete_orphans,
    find_orphaned_objects,
)


def _arguments():
    parser = argparse.ArgumentParser(
        description="Dry-run orphaned school R2 object cleanup"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="permit deletion after all other safeguards",
    )
    parser.add_argument("--confirm-delete-orphans", action="store_true")
    parser.add_argument("--max-deletes", type=int, default=0)
    parser.add_argument("--minimum-age-hours", type=int, default=24)
    parser.add_argument("--allow-production", action="store_true")
    return parser.parse_args()


def main() -> int:
    args = _arguments()
    if args.minimum_age_hours < 24:
        print("REFUSED: minimum age must be at least 24 hours")
        return 2
    if args.apply and not args.allow_production:
        print("REFUSED: deletion requires --allow-production")
        return 2
    if args.apply and (not args.confirm_delete_orphans or args.max_deletes <= 0):
        print(
            "REFUSED: --apply requires --confirm-delete-orphans and positive --max-deletes"
        )
        return 2

    from backend.extensions import db
    from backend.helpchain_backend.src.app import create_app
    from backend.helpchain_backend.src.models.school_private_file import (
        SchoolPrivateLessonFile,
    )

    app = create_app()
    with app.app_context():
        known_keys = [
            row[0] for row in db.session.query(SchoolPrivateLessonFile.object_key).all()
        ]
        client, bucket = _storage_client()
        keys = find_orphaned_objects(
            client=client,
            bucket=bucket,
            known_keys=known_keys,
            minimum_age=timedelta(hours=args.minimum_age_hours),
        )
        if not args.apply:
            print(f"DRY RUN: {len(keys)} eligible orphan object(s); no objects deleted")
            return 0
        deleted = delete_orphans(
            client=client,
            bucket=bucket,
            keys=keys,
            apply=True,
            max_deletes=args.max_deletes,
        )
        print(f"Deleted {deleted} pre-vetted orphan object(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

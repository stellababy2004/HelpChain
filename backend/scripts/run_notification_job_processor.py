#!/usr/bin/env python3
from __future__ import annotations

import os
import sys
import time
from pathlib import Path


def _prepare_import_path() -> None:
    this_file = Path(__file__).resolve()
    backend_dir = this_file.parents[1]
    repo_root = backend_dir.parent
    for path in (str(repo_root), str(backend_dir)):
        if path not in sys.path:
            sys.path.insert(0, path)


def school_cleanup_enabled(env) -> bool:
    """Never run private-object deletion in the main HelpChain worker."""
    return (env.get("HC_ECOLE_STAGING") == "1" and
            env.get("SCHOOL_FILE_CLEANUP_ENABLED") == "true")


def main() -> int:
    _prepare_import_path()

    interval_seconds = max(5, int(os.getenv("HC_NOTIFICATION_PROCESSOR_INTERVAL", "30")))
    batch_size = max(1, int(os.getenv("HC_NOTIFICATION_PROCESSOR_BATCH", "25")))

    from backend.helpchain_backend.src.services.notification_jobs import (
        process_pending_notifications,
    )
    from run import app

    print(
        f"[HC] notification job processor started "
        f"(interval={interval_seconds}s batch={batch_size})"
    )

    while True:
        try:
            with app.app_context():
                stats = process_pending_notifications(limit=batch_size)
                # Reuse an existing worker only when explicitly attached to
                # the isolated school runtime. Main HelpChain stays unchanged.
                if school_cleanup_enabled(os.environ):
                    from backend.helpchain_backend.src.services.school_file_deletions import (
                        process_school_file_deletions,
                    )
                    cleanup = process_school_file_deletions(limit=25)
                    print("[SCHOOL] cleanup tick: "
                          f"scanned={cleanup['scanned']} "
                          f"deleted={cleanup['deleted']} "
                          f"retried={cleanup['retried']}")
            print(
                "[HC] notification job processor tick: "
                f"scanned={stats.get('scanned', 0)} "
                f"completed={stats.get('sent', 0)} "
                f"requeued={stats.get('retried', 0)} "
                f"terminal={stats.get('failed', 0)}"
            )
        except KeyboardInterrupt:
            print("[HC] notification job processor stopped")
            return 0
        except Exception as exc:
            print(f"[HC] WARNING: notification job processor error: {exc}")
        time.sleep(interval_seconds)


if __name__ == "__main__":
    raise SystemExit(main())

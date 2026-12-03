"""Read-only school release configuration audit. Prints presence only, never secrets."""
from __future__ import annotations

import os
from urllib.parse import urlsplit


def main() -> int:
    groups = {
        "database": ("DATABASE_URL",),
        "mail": ("MAIL_SERVER", "MAIL_PORT", "MAIL_USERNAME", "MAIL_PASSWORD", "MAIL_DEFAULT_SENDER"),
        "school_storage": ("SCHOOL_OBJECT_ENDPOINT", "SCHOOL_OBJECT_BUCKET",
                           "SCHOOL_OBJECT_ACCESS_KEY", "SCHOOL_OBJECT_SECRET_KEY"),
        "parent_email": ("PARENT_COMMUNICATION_EMAIL_ENABLED", "PARENT_COMMUNICATION_EMAIL_ALLOWLIST"),
        "teacher_invitation": ("SCHOOL_TEACHER_INVITATIONS_ENABLED", "SCHOOL_TEACHER_EMAIL_ALLOWLIST"),
    }
    missing_critical = False
    for group, keys in groups.items():
        statuses = []
        for key in keys:
            present = bool(os.environ.get(key, "").strip())
            statuses.append(f"{key}={'SET' if present else 'MISSING'}")
            if group in ("database", "mail", "school_storage") and not present:
                missing_critical = True
        print(f"{group}: " + " | ".join(statuses))
    endpoint = os.environ.get("SCHOOL_OBJECT_ENDPOINT", "").strip()
    if endpoint and urlsplit(endpoint).scheme != "https":
        print("school_storage: INVALID HTTPS endpoint")
        missing_critical = True
    if missing_critical:
        print("BLOCKED: production readiness cannot be confirmed from this environment.")
        return 2
    print("Configuration keys present; external delivery/storage/DB still require staging verification.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Fail-closed, side-effect-free checks for the school staging startup.

Run before gunicorn. Never print environment values or secrets.
"""
import os
from urllib.parse import urlsplit


def check(env):
    errors = []
    db = env.get("DATABASE_URL", "")
    if urlsplit(db).scheme not in ("postgresql", "postgres"):
        errors.append("isolated PostgreSQL DATABASE_URL required")
    if not env.get("SECRET_KEY") or env.get("SECRET_KEY") == "dev-only-change-me":
        errors.append("dedicated SECRET_KEY required")
    if env.get("HC_SELFHEAL_ALLOW_DESTRUCTIVE", "").lower() == "true":
        errors.append("destructive self-heal must be disabled")
    for flag, allowlist in (
        ("PARENT_COMMUNICATION_EMAIL_ENABLED", "PARENT_COMMUNICATION_EMAIL_ALLOWLIST"),
        ("SCHOOL_TEACHER_INVITATIONS_ENABLED", "SCHOOL_TEACHER_EMAIL_ALLOWLIST"),
    ):
        enabled = env.get(flag, "false").lower()
        if enabled not in ("true", "false"):
            errors.append(f"{flag} must be true or false")
        if enabled == "true":
            if not env.get(allowlist, "").strip():
                errors.append(f"{allowlist} required when {flag} is enabled")
            if env.get("MAIL_MOCK", "false").lower() not in ("false", "0"):
                errors.append("real mail mode required for enabled invitations")
    return errors


def main():
    errors = check(os.environ)
    for error in errors:
        print(f"[SCHOOL PREFLIGHT] BLOCKED: {error}")
    if errors:
        return 2
    print("[SCHOOL PREFLIGHT] PASS (configuration shape only; external dependencies not tested)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env bash
# School pilot only. Never invoke production's render_start.sh.
set -euo pipefail

if [[ "${SCHOOL_PILOT_MODE:-}" != "true" ]]; then
  echo '[SCHOOL] Refusing to start: SCHOOL_PILOT_MODE=true required' >&2
  exit 1
fi

if [[ -z "${DATABASE_URL:-}" ]]; then
  echo '[SCHOOL] Refusing to start: isolated DATABASE_URL required' >&2
  exit 1
fi

case "${DATABASE_URL}" in
  postgresql://*|postgres://*) ;;
  *) echo '[SCHOOL] Refusing to start: persistent PostgreSQL required' >&2; exit 1 ;;
esac

if [[ -z "${SECRET_KEY:-}" || "${SECRET_KEY}" == "dev-only-change-me" ]]; then
  echo '[SCHOOL] Refusing to start: dedicated SECRET_KEY required' >&2
  exit 1
fi

if [[ "${PARENT_COMMUNICATION_EMAIL_ENABLED:-false}" == "true" ]]; then
  if [[ "${MAIL_MOCK:-false}" != "False" && "${MAIL_MOCK:-false}" != "false" ]]; then
    echo '[SCHOOL] Refusing email-enabled start: real-mail mode required' >&2
    exit 1
  fi
  if [[ "${SCHOOL_PARENT_ROLLOUT_ENABLED:-false}" == "true" ]]; then
    # Rollout requires a nonempty explicit recipient list; never send to all parents.
    if [[ -z "${PARENT_COMMUNICATION_EMAIL_ALLOWLIST:-}" ]]; then
      echo '[SCHOOL] Refusing rollout: recipient allowlist required' >&2
      exit 1
    fi
  elif [[ "${PARENT_COMMUNICATION_EMAIL_ALLOWLIST:-}" != "stiliana.stoanova@outlook.fr" ]]; then
    echo '[SCHOOL] Refusing email-enabled start: test-only allowlist required until rollout is approved' >&2
    exit 1
  fi
elif [[ "${PARENT_COMMUNICATION_EMAIL_ENABLED:-false}" != "false" ]]; then
  echo '[SCHOOL] Invalid email-enabled setting' >&2
  exit 1
fi

if [[ "${SCHOOL_TEACHER_INVITATIONS_ENABLED:-false}" == "true" ]]; then
  if [[ -z "${SCHOOL_TEACHER_EMAIL_ALLOWLIST:-}" ]]; then
    echo '[SCHOOL] Refusing teacher invitations: explicit teacher email allowlist required' >&2
    exit 1
  fi
  if [[ "${MAIL_MOCK:-false}" != "false" && "${MAIL_MOCK:-false}" != "False" ]]; then
    echo '[SCHOOL] Refusing teacher invitations: mocked mail delivery not allowed' >&2
    exit 1
  fi
elif [[ "${SCHOOL_TEACHER_INVITATIONS_ENABLED:-false}" != "false" ]]; then
  echo '[SCHOOL] Invalid teacher invitation setting' >&2
  exit 1
fi

export HC_SKIP_SELFHEAL=1
export HC_SELFHEAL_ALLOW_DESTRUCTIVE=false
export MAIL_ENABLED=false
export SESSION_COOKIE_SECURE=true

echo '[SCHOOL] Starting isolated school pilot (no admin bootstrap, no automatic migrations)'
exec gunicorn run:app --bind "0.0.0.0:${PORT:-10000}"

#!/usr/bin/env bash
# School staging only. Do not use for the main HelpChain production service.
set -euo pipefail

# Fail closed before loading Flask or opening a port. Never echo secrets.
python scripts/school_staging_preflight.py

export HC_SKIP_SELFHEAL=1
export HC_SELFHEAL_ALLOW_DESTRUCTIVE=false
export SESSION_COOKIE_SECURE=true
export HC_ECOLE_STAGING=1

# The school pilot start script has additional rollout-specific policy and
# must not be silently replaced or modified by this staging-only wrapper.
echo '[SCHOOL STAGING] Preflight passed; starting Gunicorn'
exec gunicorn run:app --bind "0.0.0.0:${PORT:-10000}"

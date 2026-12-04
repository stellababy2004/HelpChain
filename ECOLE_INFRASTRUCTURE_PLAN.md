# HelpChain École — infrastructure refactor (staging-only)

Date: 2026-12-04. Branch: refactor/ecole-infrastructure. Base: 8c0f8a3.

## Target topology
- Main product: helpchain.live; Render service helpchain (srv-d1vl3s7diees73bp5aq0). DO NOT MODIFY.
- Desired school hostname: ecole.helpchain.live (NOT configured/verified yet).
- Existing school staging: helpchain-ecole-staging.onrender.com (srv-dc8u5317lnhs73908o90), free tier, Frankfurt, auto-deploy OFF.
- Older school service: stella-projects.onrender.com (srv-d1a0qremcj7s73f1kreg). Do not delete until usage, dependencies, and traffic are verified.

## Evidence / known issues
- 2026-12-04 env-change deploy dep-dc99k3ojo6nc73buqcgg failed with port scan timeout.
- Following restart logged Gunicorn listening on 0.0.0.0:10000 at 11:05:20Z; /teachers/welcome and /parents/ returned HTTP 200 at 11:06Z.
- Email invitations are NOT yet proven delivered after latest staging environment update.
- Resend sending domain helpchain.live and sender settings require verification; never copy secrets into Git or logs.

## Read-only audit before any change
1. Inventory all school-related Render services, branches, environment variable NAMES (not secret values), domain bindings, traffic, and costs.
2. Verify DNS ownership/provider and current records for ecole.helpchain.live; inspect existing Render custom domains and certificate status.
3. Compare last proven working staging environment and startup configuration to current state; inspect mail transport and allowlist.
4. Check Git worktrees and local untracked files; no resets, clean, add-all, or unrelated edits.
5. Define startup readiness probe and targeted tests; do not infer mail delivery from HTTP 303.

## Proposed change sequence (requires separate approval for deployment/DNS)
1. Keep school code in isolated branch and worktree; minimal changes only, with targeted tests and diff review.
2. Keep staging on onrender.com during verification; no extra Render service or paid plan.
3. After successful tests and explicit authorization, bind ecole.helpchain.live to the chosen existing school service and update DNS according to Render's actual verified instructions.
4. Verify TLS, HTTPS redirect, host/cookie isolation, absolute magic-link URLs, CSRF, tenant isolation, parent and teacher E2E, and Resend delivery.
5. Preserve rollback: previous DNS record, prior Render domain mapping, known-good commit/config. Never delete older services until cutover and observation are complete.

## Current gate
Git worktree created locally only. No commit/push/deploy/DNS change. Domain cutover: NOT TESTED / NOT AUTHORIZED.

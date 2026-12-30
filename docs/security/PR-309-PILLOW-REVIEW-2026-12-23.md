# PR 309 - preliminary Pillow security review

Status: REVIEW REQUIRED. No risk acceptance or scanner suppression authorized.
Evidence: trusted evaluator run 51291280778, head 6cbecd7e, reports CVE-2026-137940. requirements-full pins 12.0.0; requirements-dev pins 12.1.0. Package index returned latest 13.0.0; fixed release not verified as available.

Source inspection: no direct ImageMath calls found in tracked Python. Gallery opens only PNG/JPEG; logo checks PNG/JPEG/WEBP after Image.open. Both enforce size limits. Logo format rejection occurs after initial parsing, so it does not prove parser non-reachability.

Local regression: 12 passed in 0.96 seconds, including benign TIFF rejection in logo and gallery. Test interpreter used Pillow 12.2.0, not the pinned runtime version. No exploit test, transitive reachability proof or production acceptance performed.

Next: verify advisory affected operation, runtime dependency and transitive reachability; repeat tests with pinned dependency in isolated environment. Keep gate blocked pending remediation or explicit owner review.

## Advisory verification and pinned-runtime regression

Official advisory: https://github.com/advisories/GHSA-rr9w-vmjp-9cg9 (updated 2026-12-22). CVSS v4 5.7 MEDIUM; affected PyPI versions <=13.0.0; no patched release listed. The affected operation is ImageMath integer division/modulo, not TIFF decoding alone. No direct ImageMath calls were found in tracked Python. Transitive reachability remains unverified.

Isolated Python 3.12.13 with Pillow 12.0.0 and Playwright 1.58.0: 15 passed, 1 warning in 6.95s, exit 0. BG/FR browser acceptance and benign TIFF rejection passed. Warning concerns in-memory rate limiting in the test environment. These results do not establish CVE remediation or non-exploitability.

Keep REVIEW REQUIRED; monitor upstream patched release. No risk acceptance, suppression, dependency change or deployment authorized.


## Isolated Pillow 13.0.0 regression evidence

Date: 2026-12-23.
PR: #309.
Reviewed head: 548d39d428f065a0009039b4306bced733d342bf.
Finding: pip-audit|cve-2026-137940|package:pillow.
Advisory: GHSA-rr9w-vmjp-9cg9.

### Runtime and reachability

CI audit identified Pillow 13.0.0 with CVE-2026-137940.
The audit returned no fix_versions. The package index
reported 13.0.0 as the latest available release at review time.

A separate local Python 3.12.13 environment was created
with Pillow 13.0.0 and requirements.txt dependencies.
The previous test environment was preserved.

Tracked Python source search found no direct ImageMath,
_imagingmath, lambda_eval or unsafe_eval references.
Static search of installed Python dependency sources,
excluding Pillow itself, returned no direct matches.

These searches reduce evidence of application reachability
but do not establish complete transitive non-reachability.

### Defense in depth

The local organization_logo.py correction restricts
Image.open to PNG, JPEG and WEBP at format selection.
The existing school gallery restricts Image.open to
PNG and JPEG.

This is defense in depth, not an upstream CVE fix.
The logo correction remains local and uncommitted.

### Regression results

Local corrected worktree, Pillow 13.0.0:

- test_ecole_image_format_regression.py: 2 passed.
- test_organization_logo.py: 10 passed.
- test_organization_logo_routes.py: 3 passed.
- test_school_gallery_security.py: 4 passed.

Total: 19 passed, 7 warnings, 13.15 seconds.
Warnings concern Flask-Limiter in-memory test storage.
No test failures.

The regression execution preserved the local logo
correction and existing worktree status.

These results apply to the corrected local worktree,
not the exact unmodified PR head or production runtime.

### Disposition proposal

Status: REVIEW REQUIRED.
No false-positive classification is asserted.
Complete CVE non-reachability is not established.
No owner risk acceptance has been granted.
No scanner suppression or baseline change is authorized.

Monitor the upstream advisory for a patched release.
When available, validate the fixed dependency in isolation,
repeat regression tests and rerun the Trusted Security Gate.

No commit, push, merge, deployment or production
modification is authorized by this review.

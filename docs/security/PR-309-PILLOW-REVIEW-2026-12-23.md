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

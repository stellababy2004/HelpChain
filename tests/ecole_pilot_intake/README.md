# École pilot intake — isolated test harness

**Not a deployed route.** All values are synthetic. The test target is an all-zero
placeholder, not a real CRM database. No integration with Notion, email, calendar,
Flask production app or any school records. Never deploy this directory.

The loopback-only server binds to 127.0.0.1:8765 and uses a private, temporary
SQLite receipt store. Disabled by default at receiver level; enabled only by
the test launcher. Duplicate IDs return the original receipt, altered payloads
return 409. No raw contact or free text persisted. Restart persistence is tested
within the same temporary store, not across deployments. The UI test prices
have no commercial meaning.

Run with Python 3.11+ and Node.js 18+, no new services:

Terminal 1:
    python tests/ecole_pilot_intake/serve_test.py

Terminal 2 (POSIX shell):
    export TEST_FIXTURE_DIR="$(mktemp -d)"
    node tests/ecole_pilot_intake/http_test.cjs
    python tests/ecole_pilot_intake/receiver.py --self-test "$TEST_FIXTURE_DIR/fr.json"

Optional browser test, only where Playwright and Chromium are already installed:
    node tests/ecole_pilot_intake/browser_test.cjs

Stop terminal 1 to remove the temporary receipt store. The browser test is
not required for HTTP test execution. No CI workflow added or triggered
intentionally by this test-only change. Actual Flask integration, persistent
cloud storage, browser acceptance and security gate must be validated before
any release; no deployment or CRM write is authorized by this package.

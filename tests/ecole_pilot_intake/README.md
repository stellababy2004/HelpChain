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

## Flask / browser acceptance (existing Windows tools)

Use Python 3.13+ on Windows, with Flask already installed, Node.js and
Puppeteer already installed, and a local Edge or Chromium executable.
Set `NODE_PATH` to the existing node_modules location if required, and set
`CHROMIUM_PATH` to the browser executable. Then run:

    python tests/ecole_pilot_intake/run_flask_acceptance.py

The launcher refuses to listen beyond loopback. The Flask registration requires
both TESTING and the explicit synthetic-test flag, verified on every request.
No canonical HelpChain app, authentication, database, external connector, or
mail configuration is imported. The Windows receiver owns a freshly created
private temporary directory; arbitrary supplied Windows DB paths are rejected.
The launcher shuts down its server and removes its receipt and download stores.

This is a test-only Flask adapter, not production integration. The standalone
WSGI receiver regression suite above runs on Unix-like systems. Browser
acceptance does not establish that the real Flask application can mount or
deploy the endpoint, or that a durable cloud CRM workflow works.

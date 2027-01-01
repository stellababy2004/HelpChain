import re
import secrets
import pyotp
from flask import g
from flask.testing import FlaskClient
import pytest
from backend.models import (
    AdminUser,
    Request,
    SocialRequest,
    SocialRequestEvent,
    Structure,
    User,
)

TEST_PASSWORD = secrets.token_urlsafe(24) + "aA1!"


class RequestIsolatedClient(FlaskClient):
    def open(self, *args, **kwargs):
        # The repository session fixture keeps an app context alive across requests.
        # Clear its request-derived cache as Flask would between real requests.
        for key in (
            "_session_admin_actor",
            "_current_admin_actor",
            "_bearer_admin_actor",
            "_login_user",
            "csrf_token",
            "csrf_valid",
            "social_actor",
        ):
            g.pop(key, None)
        return super().open(*args, **kwargs)


def token(response):
    body = response.get_data(as_text=True)
    m = re.search(r'name=["\']csrf_token["\'][^>]*value=["\']([^"\']+)', body)
    assert m, f"CSRF token absent: HTTP {response.status_code}"
    return m.group(1)


@pytest.fixture
def scenario(app, session):
    app.test_client_class = RequestIsolatedClient
    app.config.update(
        TESTING=False,
        WTF_CSRF_ENABLED=True,
        ALLOW_DEFAULT_TENANT_FALLBACK=False,
        VOLUNTEER_DEV_BYPASS_ENABLED=False,
        MFA_ENABLED=True,
        REQUIRE_ADMIN_MFA=True,
        MAIL_SUPPRESS_SEND=True,
    )
    uri = str(app.config["SQLALCHEMY_DATABASE_URI"])
    assert (
        uri.startswith("sqlite:///") and "hc-pytest-db" in uri and "test.sqlite" in uri
    )
    a = Structure(name="Synthetic A", slug="synthetic-a", status="active")
    b = Structure(name="Synthetic B", slug="synthetic-b", status="active")
    session.add_all([a, b])
    session.flush()
    u = User(
        username="synthetic-requester",
        email="synthetic@test.local",
        password_hash="x",
        role="requester",
        structure_id=b.id,
        is_active=True,
    )
    session.add(u)
    session.flush()
    secret = pyotp.random_base32()
    admin = AdminUser(
        username="synthetic-admin",
        email="synthetic-admin@test.local",
        role="admin",
        structure_id=a.id,
        is_active=True,
        mfa_enabled=True,
        totp_secret=secret,
    )
    admin.set_password(TEST_PASSWORD)
    ra = Request(
        title="Synthetic A request",
        description="synthetic",
        category="general",
        user_id=u.id,
        structure_id=a.id,
        status="open",
    )
    rb = Request(
        title="Synthetic B request",
        description="synthetic",
        category="general",
        user_id=u.id,
        structure_id=b.id,
        status="open",
    )
    sa = SocialRequest(
        structure_id=a.id,
        need_type="aide_alimentaire",
        urgency="medium",
        description="Synthetic A social",
        status="new",
    )
    sb = SocialRequest(
        structure_id=b.id,
        need_type="urgence_sociale",
        urgency="medium",
        description="Synthetic B social",
        status="new",
    )
    session.add_all([admin, ra, rb, sa, sb])
    session.commit()
    return dict(admin=admin, secret=secret, ra=ra.id, rb=rb.id, sa=sa.id, sb=sb.id)


def password_login(client, username="synthetic-admin"):
    csrf = token(client.get("/admin/login"))
    r = client.post(
        "/admin/login",
        data={"username": username, "password": TEST_PASSWORD, "csrf_token": csrf},
    )
    assert r.status_code in (302, 303) and "/admin/mfa/verify" in r.headers.get(
        "Location", ""
    )
    return r


def full_login(client, secret, username="synthetic-admin"):
    r = password_login(client, username)
    g.pop("csrf_token", None)
    csrf = token(client.get(r.headers["Location"]))
    r = client.post(
        "/admin/mfa/verify", data={"code": pyotp.TOTP(secret).now(), "csrf_token": csrf}
    )
    assert r.status_code in (302, 303)
    with client.session_transaction() as s:
        assert s.get("admin_logged_in") is True


def test_social_anonymous_detail_denied(app, scenario):
    c = app.test_client()
    r = c.get("/requests/%s" % scenario["sb"])
    assert r.status_code in (302, 303, 401, 403, 404)
    assert "Synthetic B social" not in r.get_data(as_text=True)


def test_mfa_blocks_social_until_verified(app, scenario):
    c = app.test_client()
    password_login(c)
    r = c.get("/requests")
    assert r.status_code in (302, 303, 401, 403, 404)
    assert "Synthetic B social" not in r.get_data(as_text=True)


def test_request_tenant_status(app, session, scenario):
    c = app.test_client()
    full_login(c, scenario["secret"])
    g.pop("csrf_token", None)
    r = c.get("/admin/requests/%s" % scenario["ra"])
    csrf = token(r)
    own = c.post(
        "/admin/update_status/%s" % scenario["ra"],
        data={"status": "in_progress", "csrf_token": csrf},
    )
    session.expire_all()
    assert (
        session.get(Request, scenario["ra"]).status == "in_progress"
    ), f"own status failed: {own.status_code}"
    foreign = c.post(
        "/admin/update_status/%s" % scenario["rb"],
        data={"status": "in_progress", "csrf_token": csrf},
    )
    session.expire_all()
    assert (
        session.get(Request, scenario["rb"]).status == "open"
    ), f"foreign changed: {foreign.status_code}"


def test_api_jwt_password_admin_denied(app, scenario):
    c = app.test_client()
    r = c.post(
        "/api/auth/login",
        json={"username": "synthetic-admin", "password": TEST_PASSWORD},
    )
    assert r.status_code == 403 and r.get_json() == {"error": "mfa_required"}


def test_social_anonymous_status_denied(app, session, scenario):
    c = app.test_client()
    csrf = token(c.get("/admin/login"))
    r = c.post(
        "/requests/%s/status" % scenario["sb"],
        data={"status": "resolved", "csrf_token": csrf},
    )
    session.expire_all()
    assert (
        session.get(SocialRequest, scenario["sb"]).status == "new"
    ), f"foreign status changed: HTTP {r.status_code}"


def test_social_admin_list_tenant_scope(app, scenario):
    c = app.test_client()
    full_login(c, scenario["secret"])
    r = c.get("/requests")
    body = r.get_data(as_text=True)
    assert r.status_code == 200
    assert "aide_alimentaire" in body
    assert "urgence_sociale" not in body


def test_social_all_reads_and_mutations_are_scoped(app, session, scenario):
    own = session.get(SocialRequest, scenario["sa"])
    foreign = session.get(SocialRequest, scenario["sb"])
    local_user = User(
        username="synthetic-local",
        email="local@test.local",
        password_hash="x",
        role="requester",
        structure_id=own.structure_id,
        is_active=True,
    )
    foreign_user = User(
        username="synthetic-foreign",
        email="foreign@test.local",
        password_hash="x",
        role="requester",
        structure_id=foreign.structure_id,
        is_active=True,
    )
    session.add_all([local_user, foreign_user])
    session.commit()
    local_user_id, foreign_user_id = local_user.id, foreign_user.id
    own_structure_id, foreign_structure_id = own.structure_id, foreign.structure_id
    c = app.test_client()
    full_login(c, scenario["secret"])
    for path in (
        "/requests",
        "/requests/dashboard",
        "/requests/operations",
        "/requests/new",
    ):
        response = c.get(path)
        assert response.status_code == 200
        assert "Synthetic B" not in response.get_data(as_text=True)
    assert c.get("/requests/%s" % scenario["sb"]).status_code == 404
    assert c.get("/requests?structure_id=%s" % foreign_structure_id).status_code == 404
    details = c.get("/requests/%s" % scenario["sa"])
    assert details.status_code == 200 and "Synthetic A social" in details.get_data(
        as_text=True
    )
    assert "foreign@test.local" not in details.get_data(as_text=True)
    csrf = token(details)
    before = session.query(SocialRequestEvent).count()
    for suffix, data in [
        ("assign", {"assigned_to_user_id": str(foreign_user_id)}),
        ("unassign", {}),
        ("status", {"status": "resolved"}),
        ("note", {"note": "synthetic foreign note"}),
    ]:
        data["csrf_token"] = csrf
        response = c.post("/requests/%s/%s" % (scenario["sb"], suffix), data=data)
        assert response.status_code == 404
    session.expire_all()
    assert session.get(SocialRequest, scenario["sb"]).status == "new"
    assert session.get(SocialRequest, scenario["sb"]).assigned_to_user_id is None
    assert session.query(SocialRequestEvent).count() == before
    response = c.post(
        "/requests/new",
        data={
            "structure_id": foreign_structure_id,
            "need_type": "autre",
            "description": "foreign create",
            "csrf_token": csrf,
        },
    )
    assert response.status_code == 404
    assert (
        session.query(SocialRequest).filter_by(description="foreign create").count()
        == 0
    )
    response = c.post(
        "/requests/%s/assign" % scenario["sa"],
        data={"assigned_to_user_id": foreign_user_id, "csrf_token": csrf},
    )
    assert response.status_code in (302, 303)
    session.expire_all()
    assert session.get(SocialRequest, scenario["sa"]).assigned_to_user_id is None
    response = c.post(
        "/requests/%s/assign" % scenario["sa"],
        data={"assigned_to_user_id": local_user_id, "csrf_token": csrf},
    )
    assert response.status_code in (302, 303)
    session.expire_all()
    assert (
        session.get(SocialRequest, scenario["sa"]).assigned_to_user_id == local_user_id
    )
    response = c.post(
        "/requests/%s/unassign" % scenario["sa"], data={"csrf_token": csrf}
    )
    assert response.status_code in (302, 303)
    session.expire_all()
    assert session.get(SocialRequest, scenario["sa"]).assigned_to_user_id is None
    response = c.post(
        "/requests/%s/status" % scenario["sa"],
        data={"status": "resolved", "csrf_token": csrf},
    )
    assert response.status_code in (302, 303)
    session.expire_all()
    assert session.get(SocialRequest, scenario["sa"]).status == "resolved"
    response = c.post(
        "/requests/%s/note" % scenario["sa"],
        data={"note": "synthetic local note", "csrf_token": csrf},
    )
    assert response.status_code in (302, 303)
    assert (
        session.query(SocialRequestEvent)
        .filter_by(request_id=scenario["sa"], event_type="internal_note")
        .count()
        == 1
    )
    response = c.post(
        "/requests/new",
        data={
            "structure_id": own_structure_id,
            "need_type": "autre",
            "description": "local create",
            "csrf_token": csrf,
        },
    )
    assert response.status_code in (302, 303)
    assert (
        session.query(SocialRequest)
        .filter_by(description="local create", structure_id=own_structure_id)
        .count()
        == 1
    )


def test_social_readonly_cannot_mutate(app, session, scenario):
    own = session.get(SocialRequest, scenario["sa"])
    readonly = AdminUser(
        username="synthetic-readonly",
        email="readonly@test.local",
        role="readonly",
        structure_id=own.structure_id,
        is_active=True,
        mfa_enabled=False,
    )
    readonly.set_password(TEST_PASSWORD)
    session.add(readonly)
    session.commit()
    c = app.test_client()
    csrf = token(c.get("/admin/login"))
    login = c.post(
        "/admin/login",
        data={
            "username": "synthetic-readonly",
            "password": TEST_PASSWORD,
            "csrf_token": csrf,
        },
    )
    assert login.status_code in (302, 303)
    with c.session_transaction() as state:
        assert state.get("admin_logged_in") is True
    details = c.get("/requests/%s" % scenario["sa"])
    assert details.status_code == 200
    csrf = token(details)
    before = session.query(SocialRequestEvent).count()
    response = c.post(
        "/requests/%s/status" % scenario["sa"],
        data={"status": "resolved", "csrf_token": csrf},
    )
    assert response.status_code == 403
    session.expire_all()
    assert session.get(SocialRequest, scenario["sa"]).status == "new"
    assert session.query(SocialRequestEvent).count() == before


def test_social_csrf_is_required(app, session, scenario):
    c = app.test_client()
    full_login(c, scenario["secret"])
    response = c.post(
        "/requests/%s/status" % scenario["sa"], data={"status": "resolved"}
    )
    assert response.status_code == 400
    session.expire_all()
    assert session.get(SocialRequest, scenario["sa"]).status == "new"


def test_social_ops_can_change_own_status(app, session, scenario):
    own = session.get(SocialRequest, scenario["sa"])
    ops = AdminUser(
        username="synthetic-ops",
        email="ops@test.local",
        role="ops",
        structure_id=own.structure_id,
        is_active=True,
        mfa_enabled=False,
    )
    ops.set_password(TEST_PASSWORD)
    session.add(ops)
    session.commit()
    c = app.test_client()
    csrf = token(c.get("/admin/login"))
    r = c.post(
        "/admin/login",
        data={
            "username": "synthetic-ops",
            "password": TEST_PASSWORD,
            "csrf_token": csrf,
        },
    )
    assert r.status_code in (302, 303)
    with c.session_transaction() as state:
        assert state.get("admin_logged_in") is True
    csrf = token(c.get("/requests/%s" % scenario["sa"]))
    r = c.post(
        "/requests/%s/status" % scenario["sa"],
        data={"status": "resolved", "csrf_token": csrf},
    )
    assert r.status_code in (302, 303)
    session.expire_all()
    assert session.get(SocialRequest, scenario["sa"]).status == "resolved"
    r = c.post(
        "/requests/%s/status" % scenario["sb"],
        data={"status": "resolved", "csrf_token": csrf},
    )
    assert r.status_code == 404
    session.expire_all()
    assert session.get(SocialRequest, scenario["sb"]).status == "new"


def test_social_global_superadmin_can_access_both_organizations(app, session, scenario):
    secret = pyotp.random_base32()
    admin = AdminUser(
        username="synthetic-global",
        email="global@test.local",
        role="superadmin",
        structure_id=None,
        is_active=True,
        mfa_enabled=True,
        totp_secret=secret,
    )
    admin.set_password(TEST_PASSWORD)
    session.add(admin)
    session.commit()
    c = app.test_client()
    full_login(c, secret, "synthetic-global")
    r = c.get("/requests")
    body = r.get_data(as_text=True)
    assert (
        r.status_code == 200
        and "aide_alimentaire" in body
        and "urgence_sociale" in body
    )
    assert c.get("/requests/%s" % scenario["sb"]).status_code == 200


# Additional P0 coverage: production-like fixture, existing policy unchanged.
def _social_write_cases(session, scenario):
    own = session.get(SocialRequest, scenario["sa"])
    user = User(
        username="p0-extra-assignee",
        email="p0-extra-assignee@test.local",
        password_hash="x",
        role="requester",
        structure_id=own.structure_id,
        is_active=True,
    )
    session.add(user)
    session.commit()
    base = f"/requests/{own.id}"
    return [
        (f"{base}/assign", {"assigned_to_user_id": str(user.id)}),
        (f"{base}/unassign", {}),
        (f"{base}/status", {"status": "resolved"}),
        (f"{base}/note", {"note": "p0 extra negative note"}),
        (
            "/requests/new",
            {
                "structure_id": str(own.structure_id),
                "need_type": "autre",
                "description": "p0 extra negative create",
            },
        ),
    ]


def _social_state(session, scenario):
    session.expire_all()
    own = session.get(SocialRequest, scenario["sa"])
    other = session.get(SocialRequest, scenario["sb"])
    return (
        own.status,
        own.assigned_to_user_id,
        other.status,
        other.assigned_to_user_id,
        session.query(SocialRequest).count(),
        session.query(SocialRequestEvent).count(),
    )


@pytest.mark.parametrize(
    "condition",
    [
        "pending_mfa",
        "expired_mfa",
        "readonly",
        "suspended",
        "deactivated",
        "missing_tenant",
    ],
)
def test_p0_social_remaining_write_guards(app, session, scenario, condition):
    from datetime import UTC, datetime, timedelta

    cases = _social_write_cases(session, scenario)
    admin = scenario["admin"]
    c = app.test_client()
    if condition == "pending_mfa":
        login = password_login(c)
        csrf = token(c.get(login.headers["Location"]))
    else:
        full_login(c, scenario["secret"])
        csrf = token(c.get(f"/requests/{scenario['sa']}"))
        if condition == "expired_mfa":
            with c.session_transaction() as state:
                state["mfa_ok_until"] = (
                    datetime.now(UTC) - timedelta(minutes=5)
                ).isoformat()
        elif condition == "readonly":
            admin.role = "readonly"
        elif condition == "suspended":
            session.get(Structure, admin.structure_id).status = "suspended"
        elif condition == "deactivated":
            admin.is_active = False
        elif condition == "missing_tenant":
            admin.structure_id = None
        session.commit()

    before = _social_state(session, scenario)
    for path, data in cases:
        r = c.post(path, data={**data, "csrf_token": csrf}, follow_redirects=False)
        if condition in {"pending_mfa", "expired_mfa"}:
            assert r.status_code in (302, 303) and "/admin/mfa/" in r.headers.get(
                "Location", ""
            ), (path, r.status_code)
        elif condition in {"readonly", "missing_tenant"}:
            assert r.status_code in (403, 404), (path, r.status_code)
        else:
            assert r.status_code in (302, 303, 400, 401, 403, 404), (
                path,
                r.status_code,
            )
        assert _social_state(session, scenario) == before, (condition, path)


def test_p0_social_remaining_csrf_guards(app, session, scenario):
    cases = _social_write_cases(session, scenario)
    c = app.test_client()
    full_login(c, scenario["secret"])
    assert c.get(f"/requests/{scenario['sa']}").status_code == 200
    before = _social_state(session, scenario)
    for path, data in cases:
        for csrf in ({}, {"csrf_token": "invalid-synthetic-csrf"}):
            # Missing status CSRF already covered in the original suite.
            if path.endswith("/status") and not csrf:
                continue
            r = c.post(path, data={**data, **csrf})
            assert r.status_code == 400, (path, r.status_code)
            assert _social_state(session, scenario) == before


def test_p0_scoped_superadmin_social_foreign_writes(app, session, scenario):
    admin = scenario["admin"]
    admin.role = "superadmin"
    session.commit()
    cases = _social_write_cases(session, scenario)
    c = app.test_client()
    full_login(c, scenario["secret"])
    own = c.get(f"/requests/{scenario['sa']}")
    assert own.status_code == 200
    csrf = token(own)
    assert c.get(f"/requests/{scenario['sb']}").status_code == 404
    before = _social_state(session, scenario)
    for path, data in cases:
        if path == "/requests/new":
            data = {
                **data,
                "structure_id": str(
                    session.get(SocialRequest, scenario["sb"]).structure_id
                ),
            }
        else:
            path = path.replace(f"/{scenario['sa']}/", f"/{scenario['sb']}/")
        r = c.post(path, data={**data, "csrf_token": csrf})
        assert r.status_code == 404, (path, r.status_code)
        assert _social_state(session, scenario) == before


@pytest.mark.parametrize(
    "action",
    ["assign", "unassign", "note", "archive", "delete", "restore-deleted", "unlock"],
)
def test_p0_scoped_superadmin_request_foreign_mutation(app, session, scenario, action):
    from datetime import UTC, datetime
    from backend.models import RequestActivity

    scenario["admin"].role = "superadmin"
    foreign = session.get(Request, scenario["rb"])
    other = AdminUser(
        username="p0-foreign-owner",
        email="p0-foreign-owner@test.local",
        role="admin",
        structure_id=foreign.structure_id,
        is_active=True,
    )
    other.set_password(TEST_PASSWORD)
    session.add(other)
    session.flush()
    if action in {"unassign", "unlock"}:
        foreign.owner_id = other.id
        foreign.owned_at = datetime.now(UTC)
    if action in {"delete", "restore-deleted"}:
        foreign.is_archived = True
        foreign.archived_at = datetime.now(UTC)
        if action == "restore-deleted":
            foreign.deleted_at = datetime.now(UTC)
    session.commit()

    def state():
        session.expire_all()
        row = session.get(Request, scenario["rb"])
        return (
            row.status,
            row.owner_id,
            row.owned_at,
            row.is_archived,
            row.archived_at,
            row.deleted_at,
            session.query(RequestActivity).filter_by(request_id=row.id).count(),
        )

    before = state()
    c = app.test_client()
    full_login(c, scenario["secret"])
    own = c.get(f"/admin/requests/{scenario['ra']}")
    assert own.status_code == 200
    csrf = token(own)
    r = c.post(
        f"/admin/requests/{scenario['rb']}/{action}",
        data={"csrf_token": csrf, "note": "p0 synthetic foreign note"},
    )
    assert state() == before, (action, r.status_code)
    assert r.status_code in (403, 404), (action, r.status_code)

    if action == "unlock":
        # Keep the existing negative assertion and prove legitimate unlocks.
        own_row = session.get(Request, scenario["ra"])
        own_row.owner_id = scenario["admin"].id
        own_row.owned_at = datetime.now(UTC)
        session.commit()
        own_events = (
            session.query(RequestActivity)
            .filter_by(request_id=own_row.id, action="unlock")
            .count()
        )
        r = c.post(
            f"/admin/requests/{scenario['ra']}/unlock",
            data={"csrf_token": csrf},
        )
        assert r.status_code in (302, 303)
        session.expire_all()
        assert own_row.owner_id is None and own_row.owned_at is None
        assert (
            session.query(RequestActivity)
            .filter_by(request_id=own_row.id, action="unlock")
            .count()
            == own_events + 1
        )
        assert state() == before

        secret = pyotp.random_base32()
        global_admin = AdminUser(
            username="p0-global-unlock",
            email="p0-global-unlock@test.local",
            role="superadmin",
            structure_id=None,
            is_active=True,
            mfa_enabled=True,
            totp_secret=secret,
        )
        global_admin.set_password(TEST_PASSWORD)
        session.add(global_admin)
        session.commit()
        global_client = app.test_client()
        full_login(global_client, secret, global_admin.username)
        details = global_client.get(f"/admin/requests/{scenario['rb']}")
        assert details.status_code == 200
        events = (
            session.query(RequestActivity)
            .filter_by(request_id=scenario["rb"], action="unlock")
            .count()
        )
        r = global_client.post(
            f"/admin/requests/{scenario['rb']}/unlock",
            data={"csrf_token": token(details)},
        )
        assert r.status_code in (302, 303)
        session.expire_all()
        unlocked = session.get(Request, scenario["rb"])
        assert unlocked.owner_id is None and unlocked.owned_at is None
        assert (
            session.query(RequestActivity)
            .filter_by(request_id=unlocked.id, action="unlock")
            .count()
            == events + 1
        )


def test_p0_request_bulk_mixed_tenants(app, session, scenario):
    from backend.models import RequestActivity

    scenario["admin"].role = "superadmin"
    session.commit()
    c = app.test_client()
    full_login(c, scenario["secret"])
    csrf = token(c.get(f"/admin/requests/{scenario['ra']}"))
    before = session.query(RequestActivity).filter_by(request_id=scenario["rb"]).count()
    r = c.post(
        "/admin/requests/bulk",
        data={
            "csrf_token": csrf,
            "bulk_action": "set_status_in_progress",
            "selected_ids": [str(scenario["ra"]), str(scenario["rb"])],
        },
    )
    session.expire_all()
    assert session.get(Request, scenario["rb"]).status == "open"
    assert (
        session.query(RequestActivity).filter_by(request_id=scenario["rb"]).count()
        == before
    )
    assert session.get(Request, scenario["ra"]).status == "in_progress", r.status_code


def test_p0_jwt_invalid_claims_and_live_actor(app, session, scenario):
    from datetime import UTC, datetime, timedelta
    import jwt
    from backend.helpchain_backend.src.jwt_utils import (
        encode_access_token,
        decode_token,
    )

    admin = scenario["admin"]
    admin.role = "ops"
    session.commit()
    valid = encode_access_token(admin.id)
    c = app.test_client()

    def headers(token_value):
        # The shared app context keeps g alive between simulated HTTP requests.
        for key in (
            "api_claims",
            "api_user_id",
            "admin_actor",
            "api_role",
            "api_is_admin",
        ):
            g.pop(key, None)
        return {"Authorization": f"Bearer {token_value}"}

    # Prove this endpoint accepts a valid scoped ops token before rejecting variants.
    response = c.get("/api/dashboard", headers=headers(valid))
    assert response.status_code == 200, response.status_code
    claims = decode_token(valid, "access")
    variants = [
        (
            {
                **claims,
                "exp": int((datetime.now(UTC) - timedelta(hours=1)).timestamp()),
            },
            app.config["SECRET_KEY"],
        ),
        ({**claims, "typ": "refresh"}, app.config["SECRET_KEY"]),
        ({**claims, "aud": "synthetic-wrong-audience"}, app.config["SECRET_KEY"]),
        ({**claims, "iss": "synthetic-wrong-issuer"}, app.config["SECRET_KEY"]),
        (claims, secrets.token_hex(32)),
    ]
    for payload, key in variants:
        invalid = jwt.encode(payload, key, algorithm=app.config["JWT_ALG"])
        response = c.get("/api/dashboard", headers=headers(invalid))
        assert response.status_code == 401, response.status_code
    for role, active in [("readonly", True), ("ops", False)]:
        admin.role = role
        admin.is_active = active
        session.commit()
        response = c.get("/api/dashboard", headers=headers(valid))
        assert response.status_code in (401, 403), response.status_code


def test_p0_ops_social_remaining_foreign_writes(app, session, scenario):
    admin = scenario["admin"]
    admin.role = "ops"
    session.commit()
    cases = _social_write_cases(session, scenario)
    c = app.test_client()
    full_login(c, scenario["secret"])
    csrf = token(c.get(f"/requests/{scenario['sa']}"))
    assert c.get(f"/requests/{scenario['sb']}").status_code == 404
    before = _social_state(session, scenario)
    for path, data in cases:
        # The original suite already checks ops foreign status.
        if path.endswith("/status"):
            continue
        if path == "/requests/new":
            data = {
                **data,
                "structure_id": str(
                    session.get(SocialRequest, scenario["sb"]).structure_id
                ),
            }
        else:
            path = path.replace(f"/{scenario['sa']}/", f"/{scenario['sb']}/")
        r = c.post(path, data={**data, "csrf_token": csrf})
        assert r.status_code == 404, (path, r.status_code)
        assert _social_state(session, scenario) == before


def test_p0_bearer_request_scope_and_refresh_revocation(app, session, scenario):
    from backend.models import RequestLog

    admin = scenario["admin"]
    admin.role = "ops"
    session.commit()
    c = app.test_client()
    login = c.post(
        "/api/auth/login", json={"username": admin.username, "password": TEST_PASSWORD}
    )
    assert login.status_code == 200
    issued = login.get_json()
    access = issued["access_token"]
    refresh = issued["refresh_token"]

    def headers():
        for key in (
            "api_claims",
            "api_user_id",
            "admin_actor",
            "api_role",
            "api_is_admin",
        ):
            g.pop(key, None)
        return {"Authorization": f"Bearer {access}"}

    # Positive bearer read isolates one tenant; positive mutation is not a CSRF rejection.
    dashboard = c.get("/api/dashboard", headers=headers())
    assert dashboard.status_code == 200
    assert dashboard.get_json()["total_requests"] == 1
    before = session.query(RequestLog).filter_by(request_id=scenario["rb"]).count()
    own = c.post(
        "/api/admin/change_status",
        headers=headers(),
        json={"request_id": scenario["ra"], "status": "in_progress"},
    )
    assert own.status_code == 200
    foreign = c.post(
        "/api/admin/change_status",
        headers=headers(),
        json={"request_id": scenario["rb"], "status": "in_progress"},
    )
    assert foreign.status_code == 404
    session.expire_all()
    assert session.get(Request, scenario["ra"]).status == "in_progress"
    assert session.get(Request, scenario["rb"]).status == "open"
    assert (
        session.query(RequestLog).filter_by(request_id=scenario["rb"]).count() == before
    )

    rotated = c.post("/api/auth/refresh", json={"refresh_token": refresh})
    assert rotated.status_code == 200
    assert (
        c.post("/api/auth/refresh", json={"refresh_token": refresh}).status_code == 401
    )
    fresh = rotated.get_json()["refresh_token"]
    assert c.post("/api/auth/logout", json={"refresh_token": fresh}).status_code == 200
    revoked = c.post("/api/auth/refresh", json={"refresh_token": fresh})
    assert revoked.status_code == 401 and revoked.get_json() == {
        "error": "refresh_revoked"
    }

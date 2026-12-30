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

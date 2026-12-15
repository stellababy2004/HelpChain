"""Tenant-bound admin access to parent communications."""

import secrets
from datetime import timedelta
from urllib.parse import urlsplit

import pytest

from backend.models import AdminUser, Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import ParentContact


def _admin_login(client, app, admin):
    with client.session_transaction() as state:
        state["_user_id"] = str(admin.id)
        state["user_id"] = admin.id
        state["role"] = "admin"
        state["is_authenticated"] = True
        state["is_admin"] = True
        state["admin_logged_in"] = True
        state["admin_id"] = admin.id
        state["admin_auth_version"] = admin.auth_version
        state["mfa_required"] = True
        state[app.config.get("MFA_SESSION_KEY", "mfa_ok")] = True
        state["mfa_ok_until"] = (utc_now() + timedelta(minutes=30)).isoformat()
        state["admin_mfa_last_verified"] = 4102444800
        state["admin_mfa_user_id"] = admin.id


@pytest.fixture
def school_admins(session):
    first = Structure(name="Admin school A", slug="parent-admin-school-a")
    second = Structure(name="Admin school B", slug="parent-admin-school-b")
    session.add_all([first, second])
    session.flush()
    admins = [
        AdminUser(
            username=f"parent-school-{suffix}-admin",
            email=f"parent-{suffix}-admin@test.local",
            password_hash="x",
            role="admin",
            structure=school,
            is_active=True,
            mfa_enabled=True,
            totp_secret="test-mfa-secret",
        )
        for suffix, school in (("a", first), ("b", second))
    ]
    parent_a = ParentContact(structure_id=first.id, email="parent-a@test.local")
    parent_b = ParentContact(structure_id=second.id, email="parent-b-private@test.local")
    session.add_all([*admins, parent_a, parent_b])
    session.commit()
    return (*admins, parent_a, parent_b)


def test_admin_parent_contacts_are_tenant_scoped(app, session, school_admins):
    first, second, parent_a, parent_b = school_admins
    client = app.test_client()
    _admin_login(client, app, first)
    other_client = app.test_client()
    _admin_login(other_client, app, second)

    for browser, own, other in (
        (client, parent_a, parent_b),
        (other_client, parent_b, parent_a),
    ):
        # The database fixture holds an app context across the test. Give each
        # request its own context so Flask-Login and actor caches are independent.
        with app.app_context():
            response = browser.get(
                "/admin/parent-communications/",
                headers={"Authorization": f"Bearer {secrets.token_urlsafe(32)}"},
            )
        assert response.status_code == 200
        assert own.email.encode() in response.data
        assert other.email.encode() not in response.data

    response = client.post(f"/admin/parent-communications/contacts/{parent_b.id}/delete")
    assert response.status_code == 404
    session.refresh(parent_b)
    assert parent_b.deleted_at is None


def test_school_admin_rechecks_expired_mfa(app, school_admins):
    admin, _, _, _ = school_admins
    app.config.update(TESTING=False, MFA_ENABLED=True, REQUIRE_ADMIN_MFA=True)
    client = app.test_client()
    _admin_login(client, app, admin)
    assert client.get("/admin/parent-communications/").status_code == 200

    with client.session_transaction() as state:
        state["mfa_ok_until"] = (utc_now() - timedelta(seconds=1)).isoformat()

    response = client.get("/admin/parent-communications/")
    assert response.status_code in {302, 303}
    assert urlsplit(response.headers["Location"]).path == "/admin/mfa/verify"


@pytest.mark.parametrize("version_present", [True, False])
def test_school_admin_rejects_unverifiable_session(
    app, session, school_admins, version_present
):
    admin, _, _, _ = school_admins
    client = app.test_client()
    _admin_login(client, app, admin)
    assert client.get("/admin/parent-communications/").status_code == 200

    if version_present:
        admin.auth_version += 1
        session.commit()
    else:
        with client.session_transaction() as state:
            state.pop("admin_auth_version")

    response = client.get("/admin/parent-communications/")
    assert response.status_code == 303
    assert urlsplit(response.headers["Location"]).path == "/admin/login"
    with client.session_transaction() as state:
        assert "admin_logged_in" not in state

"""Tenant-bound admin access to parent communications."""
from datetime import timedelta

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
        state["mfa_required"] = True
        state[app.config.get("MFA_SESSION_KEY", "mfa_ok")] = True
        state["mfa_ok_until"] = (utc_now() + timedelta(minutes=30)).isoformat()
        state["admin_mfa_last_verified"] = 4102444800
        state["admin_mfa_user_id"] = admin.id


def test_admin_parent_contacts_are_tenant_scoped(app, session):
    first = Structure(name="Admin school A", slug="parent-admin-school-a")
    second = Structure(name="Admin school B", slug="parent-admin-school-b")
    session.add_all([first, second])
    session.flush()
    admin = AdminUser(username="parent-school-a-admin", email="parent-a-admin@test.local",
                      password_hash="x", role="admin", structure=first,
                      is_active=True, mfa_enabled=True, totp_secret="test-mfa-secret")
    parent_a = ParentContact(structure_id=first.id, email="parent-a@test.local")
    parent_b = ParentContact(structure_id=second.id, email="parent-b-private@test.local")
    session.add_all([admin, parent_a, parent_b])
    session.commit()
    client = app.test_client()
    _admin_login(client, app, admin)
    response = client.get("/admin/parent-communications/")
    assert response.status_code == 200
    assert b"parent-a@test.local" in response.data
    assert b"parent-b-private@test.local" not in response.data
    response = client.post(f"/admin/parent-communications/contacts/{parent_b.id}/delete")
    assert response.status_code == 404
    session.refresh(parent_b)
    assert parent_b.deleted_at is None

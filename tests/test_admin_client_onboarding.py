from __future__ import annotations

import json
from datetime import timedelta
import pytest


def _login_admin(client, admin_user):
    with client.session_transaction() as sess:
        sess["_user_id"] = str(admin_user.id)
        sess["user_id"] = admin_user.id
        sess["role"] = admin_user.role
        sess["is_authenticated"] = True
        sess["is_admin"] = True
        sess["admin_logged_in"] = True
        sess["admin_id"] = admin_user.id
        sess["mfa_required"] = True
        sess["mfa_ok_until"] = "4102444800"
        sess["admin_mfa_last_verified"] = 4102444800
        sess["admin_mfa_user_id"] = admin_user.id


def _make_structure(session, *, name="Structure Client", slug="structure-client"):
    from backend.models import Structure

    structure = Structure(name=name, slug=slug, status="active")
    session.add(structure)
    session.commit()
    return structure


def _make_admin(
    session,
    *,
    username,
    email,
    role="admin",
    structure_id=None,
    must_change_password=False,
    temporary_password_expires_at=None,
    onboarding_step=None,
    onboarding_completed_at=None,
):
    from backend.models import AdminUser

    admin = AdminUser(
        username=username,
        email=email,
        password_hash="x",
        role=role,
        is_active=True,
        structure_id=structure_id,
        must_change_password=must_change_password,
        temporary_password_expires_at=temporary_password_expires_at,
        onboarding_step=onboarding_step,
        onboarding_completed_at=onboarding_completed_at,
    )
    session.add(admin)
    session.commit()
    return admin


def test_new_structure_admin_redirected_to_onboarding(client, session):
    structure = _make_structure(session)
    admin = _make_admin(
        session,
        username="client_admin",
        email="client_admin@test.local",
        structure_id=structure.id,
        must_change_password=True,
        onboarding_step="welcome",
    )
    _login_admin(client, admin)

    response = client.get("/admin/", follow_redirects=False)

    assert response.status_code == 302 or response.status_code == 303
    assert response.headers.get("Location", "").endswith("/admin/onboarding")


def test_completed_onboarding_admin_can_access_dashboard(client, session):
    from backend.models import utc_now

    structure = _make_structure(session, name="Structure Ready", slug="structure-ready")
    admin = _make_admin(
        session,
        username="client_ready",
        email="client_ready@test.local",
        structure_id=structure.id,
        must_change_password=False,
        onboarding_step="complete",
        onboarding_completed_at=utc_now(),
    )
    _login_admin(client, admin)

    response = client.get("/admin/", follow_redirects=False)

    assert response.status_code == 302 or response.status_code == 303
    assert "/admin/onboarding" not in (response.headers.get("Location") or "")


def test_superadmin_not_trapped_in_client_onboarding(client, session):
    admin = _make_admin(
        session,
        username="global_superadmin",
        email="global_superadmin@test.local",
        role="superadmin",
        structure_id=None,
        must_change_password=True,
        onboarding_step="welcome",
    )
    _login_admin(client, admin)

    response = client.get("/admin/", follow_redirects=False)

    assert response.status_code == 302 or response.status_code == 303
    assert "/admin/onboarding" not in (response.headers.get("Location") or "")


def test_global_superadmin_with_temporary_password_is_sent_to_change_password(
    client, session
):
    admin = _make_admin(
        session,
        username="global_superadmin_change",
        email="global_superadmin_change@test.local",
        role="superadmin",
        structure_id=None,
        must_change_password=True,
        onboarding_step="welcome",
    )
    _login_admin(client, admin)

    response = client.get("/admin/", follow_redirects=False)

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/admin/change-password")


def test_expired_temporary_password_cannot_open_change_password_directly(
    client, session
):
    from backend.models import utc_now

    admin = _make_admin(
        session,
        username="global_superadmin_expired",
        email="global_superadmin_expired@test.local",
        role="superadmin",
        structure_id=None,
        must_change_password=True,
        temporary_password_expires_at=utc_now() - timedelta(minutes=1),
    )
    _login_admin(client, admin)

    response = client.get("/admin/change-password", follow_redirects=False)

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/admin/login")
    with client.session_transaction() as browser:
        assert "admin_logged_in" not in browser
    session.refresh(admin)
    assert admin.must_change_password is True
    assert admin.temporary_password_expires_at is not None


def test_global_superadmin_password_change_clears_temporary_access_flags(
    client, session
):
    from backend.models import utc_now

    admin = _make_admin(
        session,
        username="global_superadmin_password",
        email="global_superadmin_password@test.local",
        role="superadmin",
        structure_id=None,
        must_change_password=True,
        temporary_password_expires_at=utc_now() + timedelta(minutes=10),
    )
    admin.set_password("TemporaryPass123")
    session.commit()
    _login_admin(client, admin)

    response = client.post(
        "/admin/change-password",
        data={
            "current_password": "TemporaryPass123",
            "new_password": "PermanentPass123",
            "confirm_password": "PermanentPass123",
        },
        follow_redirects=False,
    )

    assert response.status_code in (302, 303)
    assert response.headers["Location"].endswith("/admin/change-password")
    session.refresh(admin)
    assert admin.must_change_password is False
    assert admin.temporary_password_expires_at is None
    assert admin.check_password("PermanentPass123") is True


def test_password_change_step_validates_confirmation_mismatch(client, session):
    structure = _make_structure(
        session, name="Structure Password", slug="structure-password"
    )
    admin = _make_admin(
        session,
        username="client_password",
        email="client_password@test.local",
        structure_id=structure.id,
        must_change_password=True,
        onboarding_step="secure_access",
    )
    _login_admin(client, admin)

    response = client.post(
        "/admin/onboarding/step",
        data={
            "step": "secure_access",
            "new_password": "SecurePass123",
            "confirm_password": "DifferentPass123",
        },
        follow_redirects=False,
    )

    session.refresh(admin)
    assert response.status_code == 302 or response.status_code == 303
    assert response.headers.get("Location", "").endswith("/admin/onboarding")
    assert admin.must_change_password is True
    assert admin.onboarding_step == "secure_access"


def test_onboarding_complete_sets_completed_at(client, session):
    structure = _make_structure(
        session, name="Structure Finish", slug="structure-finish"
    )
    admin = _make_admin(
        session,
        username="client_finish",
        email="client_finish@test.local",
        structure_id=structure.id,
        must_change_password=False,
        onboarding_step="complete",
    )
    _login_admin(client, admin)

    response = client.post(
        "/admin/onboarding/complete", data={}, follow_redirects=False
    )

    session.refresh(admin)
    assert response.status_code == 302 or response.status_code == 303
    assert admin.onboarding_completed_at is not None


@pytest.mark.parametrize("role", ["readonly", "ops"])
@pytest.mark.parametrize(
    "endpoint", ["/admin/onboarding/step", "/admin/onboarding/complete"]
)
def test_limited_roles_cannot_mutate_onboarding(client, session, role, endpoint):
    structure = _make_structure(
        session, name=f"Onboarding Guard {role}", slug=f"onboarding-guard-{role}"
    )
    admin = _make_admin(
        session,
        username=f"onboarding_guard_{role}",
        email=f"onboarding-guard-{role}@test.local",
        role=role,
        structure_id=structure.id,
        onboarding_step="complete",
    )
    _login_admin(client, admin)

    data = {"step": "welcome"} if endpoint.endswith("/step") else {}
    response = client.post(endpoint, data=data, follow_redirects=False)

    assert response.status_code == 403
    session.refresh(admin)
    assert admin.onboarding_completed_at is None
    assert admin.onboarding_step == "complete"


def test_global_superadmin_keeps_onboarding_mutation_access(client, session):
    admin = _make_admin(
        session,
        username="onboarding_global_superadmin",
        email="onboarding-global-superadmin@test.local",
        role="superadmin",
        structure_id=None,
        onboarding_step="complete",
    )
    _login_admin(client, admin)

    response = client.post(
        "/admin/onboarding/complete", data={}, follow_redirects=False
    )

    assert response.status_code in (302, 303)
    assert "/admin/onboarding" not in (response.headers.get("Location") or "")


def test_onboarding_completion_review_shows_canonical_workspace_summary(
    client, session
):
    structure = _make_structure(
        session, name="Review Structure", slug="review-structure"
    )
    structure.city = "Paris"
    structure.organization_type = "ccas"
    admin = _make_admin(
        session,
        username="review_admin",
        email="review-admin@test.local",
        structure_id=structure.id,
        onboarding_step="complete",
    )
    admin.onboarding_data_json = json.dumps(
        {
            "structure_setup": {"name": "Review Structure", "city": "Paris"},
            "team_invites": {"sent": True},
        }
    )
    session.commit()
    _login_admin(client, admin)

    response = client.get("/admin/onboarding")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Review Structure" in html
    assert "Paris" in html
    assert "CCAS" in html
    assert "Demandes" in html
    assert "social_support" not in html
    assert "review-admin@test.local" in html
    assert "envoyees" in html
    assert "edit=structure_setup" in html


def test_onboarding_completion_review_can_edit_structure_setup(client, session):
    structure = _make_structure(
        session, name="Editable Structure", slug="editable-structure"
    )
    admin = _make_admin(
        session,
        username="editable_admin",
        email="editable-admin@test.local",
        structure_id=structure.id,
        onboarding_step="complete",
    )
    _login_admin(client, admin)

    response = client.get("/admin/onboarding?edit=structure_setup")

    assert response.status_code == 200
    assert b'name="organization_type"' in response.data
    session.refresh(admin)
    assert admin.onboarding_step == "complete"


def _post_structure_setup(client, *, organization_type):
    return client.post(
        "/admin/onboarding/step",
        data={
            "step": "structure_setup",
            "structure_name": "Structure Type Test",
            "city": "Paris",
            "team_size": "1-5",
            "main_need": "suivi dossiers",
            "organization_type": organization_type,
        },
        follow_redirects=False,
    )


def test_onboarding_persists_canonical_organization_type(client, session):
    from backend.helpchain_backend.src.services.adaptive_experience import (
        adaptive_modules,
        module_enabled,
        organization_capabilities,
    )

    structure = _make_structure(session, name="Type Persist", slug="type-persist")
    admin = _make_admin(
        session,
        username="type_persist_admin",
        email="type-persist@test.local",
        structure_id=structure.id,
        onboarding_step="structure_setup",
    )
    _login_admin(client, admin)

    response = _post_structure_setup(client, organization_type="ccas")

    session.refresh(structure)
    assert response.status_code in (302, 303)
    assert structure.organization_type == "ccas"
    assert organization_capabilities(structure) == (
        "social_support",
        "emergency_assistance",
    )
    modules = adaptive_modules(structure)
    assert "cases" in modules
    assert "referrals" in modules
    assert module_enabled(structure, "cases")
    assert module_enabled(structure, "referrals")
    assert not module_enabled(structure, "platform")


@pytest.mark.parametrize("organization_type", ["", "unsupported_type"])
def test_onboarding_rejects_missing_or_unknown_organization_type(
    client, session, organization_type
):
    structure = _make_structure(
        session,
        name=f"Type Invalid {organization_type or 'missing'}",
        slug=f"type-invalid-{organization_type or 'missing'}",
    )
    admin = _make_admin(
        session,
        username=f"type_invalid_{organization_type or 'missing'}",
        email=f"type-invalid-{organization_type or 'missing'}@test.local",
        structure_id=structure.id,
        onboarding_step="structure_setup",
    )
    _login_admin(client, admin)

    response = _post_structure_setup(client, organization_type=organization_type)

    session.refresh(structure)
    assert response.status_code in (302, 303)
    assert response.headers.get("Location", "").endswith("/admin/onboarding")
    assert structure.organization_type in (None, "")


def test_onboarding_structure_setup_with_type_continues_existing_flow(client, session):
    structure = _make_structure(session, name="Flow Type", slug="flow-type")
    admin = _make_admin(
        session,
        username="flow_type_admin",
        email="flow-type@test.local",
        structure_id=structure.id,
        onboarding_step="structure_setup",
    )
    _login_admin(client, admin)

    response = _post_structure_setup(client, organization_type="association")

    session.refresh(admin)
    assert response.status_code in (302, 303)
    assert response.headers.get("Location", "").endswith("/admin/onboarding")
    assert admin.onboarding_step == "invite_team"


def test_onboarding_prepares_role_scoped_invitations_without_sending_email(
    client, session, monkeypatch
):
    from backend.models import AdminUserInvitation
    import backend.mail_service as mail_service

    sent = []
    monkeypatch.setattr(
        mail_service,
        "send_notification_email",
        lambda *args, **kwargs: sent.append(args),
    )

    structure = _make_structure(session, name="Invite Roles", slug="invite-roles")
    admin = _make_admin(
        session,
        username="invite_roles_admin",
        email="invite-roles-admin@test.local",
        structure_id=structure.id,
        onboarding_step="invite_team",
    )
    _login_admin(client, admin)

    response = client.post(
        "/admin/onboarding/step",
        data={
            "step": "invite_team",
            "invite_action": "send",
            "invite_email_1": "ops-member@test.local",
            "invite_role_1": "ops",
            "invite_email_2": "readonly-member@test.local",
            "invite_role_2": "readonly",
        },
        follow_redirects=False,
    )

    assert response.status_code in (302, 303)
    invitations = (
        AdminUserInvitation.query.filter_by(structure_id=structure.id)
        .order_by(AdminUserInvitation.email)
        .all()
    )
    assert [(row.email, row.role) for row in invitations] == [
        ("ops-member@test.local", "ops"),
        ("readonly-member@test.local", "readonly"),
    ]
    assert sent == []


@pytest.mark.parametrize("partial", [False, True])
def test_prepared_invitation_summary_reports_actual_count(client, session, partial):
    from backend.models import AdminUserInvitation

    structure = _make_structure(session, slug="prepared-summary")
    admin = _make_admin(
        session,
        username="prepared_summary",
        email="prepared-summary@test.local",
        structure_id=structure.id,
        onboarding_step="invite_team",
    )
    _login_admin(client, admin)
    response = client.post(
        "/admin/onboarding/step",
        data={
            "step": "invite_team",
            "invite_action": "send",
            "invite_email_1": "first-member@test.local",
            "invite_role_1": "ops",
            "invite_email_2": (
                "first-member@test.local" if partial else "second-member@test.local"
            ),
            "invite_role_2": "readonly",
        },
    )
    assert response.status_code == 303
    session.refresh(admin)
    assert admin.onboarding_step == "first_win"
    count = 1 if partial else 2
    assert (
        AdminUserInvitation.query.filter_by(structure_id=structure.id).count() == count
    )
    invite_data = json.loads(admin.onboarding_data_json)["team_invites"]
    assert invite_data["prepared_count"] == count
    assert invite_data["sent"] is False
    admin.onboarding_step = "complete"
    session.commit()
    html = client.get("/admin/onboarding").get_data(as_text=True)
    expected = (
        "1 invitation préparée, non envoyée"
        if partial
        else "2 invitations préparées, non envoyées"
    )
    assert expected in html
    assert ("Certaines invitations n'ont pas pu être préparées." in html) == partial


@pytest.mark.parametrize(
    "destination,expected_path",
    [
        ("requests", "/admin/requests"),
        ("https://example.invalid/", "/ops/workspace"),
        ("", "/ops/workspace"),
    ],
)
def test_onboarding_completion_uses_authorized_fixed_destinations(
    client, session, destination, expected_path
):
    structure = _make_structure(session, slug="authorized-completion")
    admin = _make_admin(
        session,
        username="authorized_completion",
        email="authorized-completion@test.local",
        structure_id=structure.id,
        onboarding_step="complete",
    )
    admin.onboarding_data_json = json.dumps(
        {
            "team_invites": {
                "prepared": True,
                "emails": ["legacy@test.local"],
                "sent": False,
            },
            "first_request": {
                "created": False,
                "action": "create",
                "fallback_url": "/admin/requests/new",
            },
        }
    )
    session.commit()
    _login_admin(client, admin)
    html = client.get("/admin/onboarding").get_data(as_text=True)
    assert "1 invitation préparée, non envoyée" in html
    assert "Aucune demande n'a été créée." in html
    assert 'href="/admin/requests/new"' not in html
    response = client.post(
        "/admin/onboarding/complete",
        data={"destination": destination},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert response.headers["Location"] == expected_path
    assert client.get(expected_path).status_code == 200
    assert client.get("/admin/requests/new").status_code == 403
    session.refresh(admin)
    assert admin.onboarding_completed_at is not None


def test_client_request_intake_is_tenant_scoped(client, session):
    from backend.models import Request, utc_now

    own = _make_structure(session, slug="intake-own")
    other = _make_structure(session, name="Foreign intake tenant", slug="intake-other")
    admin = _make_admin(
        session,
        username="intake_admin",
        email="intake@test.local",
        structure_id=own.id,
        onboarding_step="complete",
        onboarding_completed_at=utc_now(),
    )
    foreign = _make_admin(
        session,
        username="foreign_intake_owner",
        email="foreign-intake@test.local",
        structure_id=other.id,
    )
    _login_admin(client, admin)
    path = "/admin/requests/client/new"
    response = client.get(path)
    assert response.status_code == 200
    assert "foreign_intake_owner" not in response.get_data(as_text=True)
    assert "Foreign intake tenant" not in response.get_data(as_text=True)
    payload = {
        "title": "Scoped intake test",
        "description": "Synthetic test",
        "person_name": "Test person",
        "city": "Paris",
        "category": "general",
        "priority": "standard",
        "structure_id": str(own.id),
    }
    assert (
        client.post(path, data={**payload, "structure_id": str(other.id)}).status_code
        == 403
    )
    assert (
        client.post(path, data={**payload, "owner_id": str(foreign.id)}).status_code
        == 403
    )
    assert session.query(Request).filter_by(title=payload["title"]).count() == 0
    response = client.post(path, data=payload)
    assert response.status_code == 303
    created = session.query(Request).filter_by(title=payload["title"]).one()
    assert created.structure_id == own.id
    assert client.get(response.headers["Location"]).status_code == 200
    assert client.get("/admin/requests/new").status_code == 403

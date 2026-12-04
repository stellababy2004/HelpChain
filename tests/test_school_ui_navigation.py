from backend.models import AdminUser, Structure
from datetime import datetime, timezone


def _login(client, admin):
    with client.session_transaction(
        environ_overrides={"HTTP_HOST": "ecole.helpchain.live"}
    ) as state:
        state["_user_id"] = str(admin.id)
        state["user_id"] = admin.id
        state["admin_id"] = admin.id
        state["admin_user_id"] = admin.id
        state["role"] = admin.role
        state["is_authenticated"] = True
        state["is_admin"] = True
        state["admin_logged_in"] = True
        state["mfa_required"] = True
        state["mfa_ok_until"] = "4102444800"
        state["admin_mfa_last_verified"] = 4102444800
        state["admin_mfa_user_id"] = admin.id


def test_school_home_has_school_navigation(client, session):
    school = Structure(name="School UI Test", slug="school-ui-test")
    session.add(school)
    session.flush()
    admin = AdminUser(
        username="school-ui-admin",
        email="school-ui@test.local",
        password_hash="x",
        role="admin",
        structure_id=school.id,
        is_active=True,
        onboarding_step="complete",
        onboarding_completed_at=datetime.now(timezone.utc),
    )
    session.add(admin)
    session.commit()
    _login(client, admin)
    response = client.get("/admin/home", headers={"Host": "ecole.helpchain.live"})
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Tableau de bord scolaire" in html
    assert "Classes et leçons" in html
    assert (
        "Orientations partenaires"
        not in html.split('<nav class="hc-admin-shellnav">', 1)[1].split("</nav>", 1)[0]
    )

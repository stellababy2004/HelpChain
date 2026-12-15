import pytest

from backend.models import AdminUser, Structure
from datetime import datetime, timezone


def _login(client, admin, host):
    with client.session_transaction(environ_overrides={"HTTP_HOST": host}) as state:
        state["_user_id"] = str(admin.id)
        state["user_id"] = admin.id
        state["admin_id"] = admin.id
        state["admin_user_id"] = admin.id
        state["role"] = admin.role
        state["is_authenticated"] = True
        state["is_admin"] = True
        state["admin_logged_in"] = True
        state["admin_auth_version"] = admin.auth_version
        state["mfa_required"] = True
        state["mfa_ok_until"] = "4102444800"
        state["admin_mfa_last_verified"] = 4102444800
        state["admin_mfa_user_id"] = admin.id


@pytest.mark.parametrize(
    "host", ["ecole.helpchain.live", "helpchain-ecole-staging.onrender.com"]
)
def test_school_home_has_school_navigation(client, session, host):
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
    _login(client, admin, host)
    response = client.get("/admin/home", headers={"Host": host})
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Tableau de bord scolaire" in html
    assert "Classes et leçons" in html
    assert "ecole-admin-compact.css" in html
    assert "hc-ecole-dashboard" in html
    assert 'class="hc-admin-shellbar__logo"' not in html
    assert (
        "Orientations partenaires"
        not in html.split('<nav class="hc-admin-shellnav">', 1)[1].split("</nav>", 1)[0]
    )
    for anchor in ("school-teachers", "school-classes", "school-memberships"):
        assert f"#{anchor}" in html
    assert 'name="lang" value="bg"' in html
    assert 'name="lang" value="fr"' in html
    lessons = client.get(
        "/admin/parent-communications/lessons?lang=fr", headers={"Host": host}
    )
    assert lessons.status_code == 200
    for anchor in ("school-teachers", "school-classes", "school-memberships"):
        assert f'id="{anchor}"' in lessons.get_data(as_text=True)

    switched = client.post(
        "/set-language",
        data={"lang": "bg", "next": "/admin/home"},
        headers={"Host": host},
    )
    assert switched.status_code == 302
    with client.session_transaction(environ_overrides={"HTTP_HOST": host}) as state:
        assert state["lang"] == "bg"
    from flask_babel import refresh
    refresh()
    bg_home = client.get("/admin/home", headers={"Host": host})
    assert bg_home.status_code == 200
    assert "lang=bg#school-teachers" in bg_home.get_data(as_text=True)
    switched = client.post(
        "/set-language",
        data={"lang": "fr", "next": "/admin/home"},
        headers={"Host": host},
    )
    assert switched.status_code == 302
    with client.session_transaction(environ_overrides={"HTTP_HOST": host}) as state:
        assert state["lang"] == "fr"

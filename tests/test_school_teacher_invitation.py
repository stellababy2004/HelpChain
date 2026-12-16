from unittest.mock import patch

import pytest
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant, SchoolTeacherAccessToken
from tests.test_school_lessons import _login


def test_teacher_activation_invitation_is_disabled_by_default(client, session):
    school = Structure(name="Invite A", slug="invite-school-a")
    other = Structure(name="Invite B", slug="invite-school-b")
    session.add_all([school, other])
    session.flush()
    director = AdminUser(username="invite-director", email="invite-director@test.invalid",
                         password_hash="x", role="admin", structure_id=school.id, is_active=True)
    teacher = SchoolTeacher(structure_id=school.id, email="invite-teacher@test.invalid", display_name="Test")
    foreign = SchoolTeacher(structure_id=other.id, email="foreign-invite@test.invalid", display_name="Foreign")
    school_class = SchoolClass(structure_id=school.id, name="Invite class")
    session.add_all([director, teacher, foreign, school_class])
    session.commit()
    _login(client, director)
    base = "/admin/parent-communications/lessons/teachers"
    assert client.post(f"{base}/{foreign.id}/activate").status_code == 404
    assert client.post(f"{base}/{teacher.id}/activate").status_code == 409
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=school_class.id))
    session.commit()
    assert client.post(f"{base}/{teacher.id}/activate").status_code == 303
    assert teacher.is_active is True
    assert client.post(f"{base}/{teacher.id}/invite").status_code == 403
    assert SchoolTeacherAccessToken.query.count() == 0
    with client.application.app_context():
        client.application.config["SCHOOL_TEACHER_INVITATIONS_ENABLED"] = True
        client.application.config["SCHOOL_TEACHER_EMAIL_ALLOWLIST"] = "someone-else@test.invalid"
        assert client.post(f"{base}/{teacher.id}/invite").status_code == 403
        assert SchoolTeacherAccessToken.query.count() == 0
        client.application.config["SCHOOL_TEACHER_EMAIL_ALLOWLIST"] = teacher.email
        with patch("backend.mail_service.send_notification_email", return_value="accepted") as send:
            assert client.post(f"{base}/{teacher.id}/invite").status_code == 303
            send.assert_called_once()
            assert send.call_args.args[0] == teacher.email
            assert send.call_args.kwargs["structure_id"] == school.id
        assert SchoolTeacherAccessToken.query.count() == 1
        stored = SchoolTeacher.query.filter_by(id=teacher.id).one()
        assert stored.last_invitation_sent_at is not None
        assert stored.last_login_at is None
        first_invitation = stored.last_invitation_sent_at
        assert SchoolTeacher.query.filter_by(id=foreign.id).one().last_invitation_sent_at is None
        assert client.get("/admin/parent-communications/lessons?lang=fr").status_code == 200
        page = client.get("/admin/parent-communications/lessons?lang=fr").get_data(as_text=True)
        assert "Dernière invitation envoyée" in page
        assert "UTC" in page
        assert client.post(f"{base}/{teacher.id}/invite").status_code == 429
        assert SchoolTeacher.query.filter_by(id=teacher.id).one().last_invitation_sent_at == first_invitation
        assert client.post(f"{base}/{teacher.id}/deactivate").status_code == 303
        session.expire_all()
        assert SchoolTeacher.query.filter_by(id=teacher.id).one().is_active is False
        assert SchoolTeacherAccessToken.query.one().used_at is not None
        client.application.config["SCHOOL_TEACHER_INVITATIONS_ENABLED"] = False
        client.application.config["SCHOOL_TEACHER_EMAIL_ALLOWLIST"] = ""

@pytest.mark.parametrize("outcome, status", [("ambiguous", 303), ("not_accepted", 503)])
def test_teacher_invitation_unconfirmed_does_not_record_sent(client, session, outcome, status):
    school = Structure(name="Unconfirmed invite", slug="unconfirmed-invite")
    session.add(school)
    session.flush()
    director = AdminUser(username="activity-director", email="activity-director@test.invalid",
                         password_hash="x", role="admin", structure_id=school.id, is_active=True)
    teacher = SchoolTeacher(structure_id=school.id, email="activity-teacher@test.invalid",
                            display_name="Activity teacher", is_active=True)
    school_class = SchoolClass(structure_id=school.id, name="Activity class")
    session.add_all([director, teacher, school_class])
    session.flush()
    teacher_id = teacher.id
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher_id, class_id=school_class.id))
    session.commit()
    _login(client, director)
    client.application.config.update(
        SCHOOL_TEACHER_INVITATIONS_ENABLED=True,
        SCHOOL_TEACHER_EMAIL_ALLOWLIST="activity-teacher@test.invalid",
    )
    with patch("backend.mail_service.send_notification_email", return_value=outcome):
        assert client.post(f"/admin/parent-communications/lessons/teachers/{teacher_id}/invite").status_code == status
    stored = SchoolTeacher.query.filter_by(id=teacher_id).one()
    assert stored.last_invitation_sent_at is None
    assert stored.last_login_at is None

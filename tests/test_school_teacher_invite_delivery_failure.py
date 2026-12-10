from unittest.mock import patch
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import (
    SchoolTeacher,
    SchoolTeacherClassGrant,
    SchoolTeacherAccessToken,
)
from tests.test_school_lessons import _login


def test_teacher_invite_failed_delivery_invalidates_link(client, session):
    school = Structure(name="Failed invite", slug="failed-invite")
    session.add(school)
    session.flush()
    director = AdminUser(
        username="failed-invite-admin",
        email="failed-invite-admin@test.invalid",
        password_hash="x",
        role="admin",
        structure_id=school.id,
        is_active=True,
    )
    teacher = SchoolTeacher(
        structure_id=school.id,
        email="failed-invite@test.invalid",
        display_name="Test",
        is_active=True,
    )
    school_class = SchoolClass(structure_id=school.id, name="Test")
    session.add_all([director, teacher, school_class])
    session.flush()
    session.add(
        SchoolTeacherClassGrant(
            structure_id=school.id, teacher_id=teacher.id, class_id=school_class.id
        )
    )
    session.commit()
    _login(client, director)
    client.application.config["SCHOOL_TEACHER_INVITATIONS_ENABLED"] = True
    client.application.config["SCHOOL_TEACHER_EMAIL_ALLOWLIST"] = teacher.email
    with patch(
        "backend.mail_service.send_notification_email", return_value="not_accepted"
    ) as send:
        response = client.post(
            f"/admin/parent-communications/lessons/teachers/{teacher.id}/invite"
        )
        assert response.status_code == 503
        send.assert_called_once()
    session.expire_all()
    token = SchoolTeacherAccessToken.query.one()
    assert token.used_at is not None
    client.application.config["SCHOOL_TEACHER_INVITATIONS_ENABLED"] = False
    client.application.config["SCHOOL_TEACHER_EMAIL_ALLOWLIST"] = ""

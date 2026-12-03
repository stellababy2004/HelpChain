from unittest.mock import patch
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
        with patch("backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification") as enqueue:
            assert client.post(f"{base}/{teacher.id}/invite").status_code == 303
            enqueue.assert_called_once()
            assert enqueue.call_args.kwargs["recipient"] == teacher.email
            assert enqueue.call_args.kwargs["structure_id"] == school.id
        assert SchoolTeacherAccessToken.query.count() == 1
        assert client.post(f"{base}/{teacher.id}/invite").status_code == 429
        assert client.post(f"{base}/{teacher.id}/deactivate").status_code == 303
        session.expire_all()
        assert SchoolTeacher.query.filter_by(id=teacher.id).one().is_active is False
        assert SchoolTeacherAccessToken.query.one().used_at is not None
        client.application.config["SCHOOL_TEACHER_INVITATIONS_ENABLED"] = False
        client.application.config["SCHOOL_TEACHER_EMAIL_ALLOWLIST"] = ""

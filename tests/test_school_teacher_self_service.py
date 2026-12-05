"""Teacher login request is privacy-preserving and limited to approved teachers."""
from unittest.mock import patch

from backend.models import Structure
from backend.helpchain_backend.src.models.school_teacher import (
    SchoolTeacher, SchoolTeacherClassGrant, SchoolTeacherAccessToken,
)
from backend.helpchain_backend.src.models.school_lessons import SchoolClass


def test_teacher_self_service_requires_approval_and_never_enumerates(client, session):
    school = Structure(name="Self service school", slug="self-service-school")
    session.add(school)
    session.flush()
    classroom = SchoolClass(structure_id=school.id, name="A")
    teacher = SchoolTeacher(structure_id=school.id, email="teacher@example.invalid",
                            display_name="Test Teacher", is_active=True)
    session.add_all([classroom, teacher])
    session.flush()
    session.add(SchoolTeacherClassGrant(
        structure_id=school.id, teacher_id=teacher.id, class_id=classroom.id))
    session.commit()

    app = client.application
    app.config.update(
        SCHOOL_TEACHER_INVITATIONS_ENABLED=False,
        SCHOOL_TEACHER_EMAIL_ALLOWLIST="teacher@example.invalid",
        WTF_CSRF_ENABLED=False,
    )
    assert b'name="email"' in client.get("/teachers/?lang=bg").data
    with patch("backend.mail_service.send_notification_email", return_value=True) as send:
        disabled = client.post("/teachers/request-link?lang=bg", data={"email": teacher.email})
        assert disabled.status_code == 200
        assert send.call_count == 0

        app.config["SCHOOL_TEACHER_INVITATIONS_ENABLED"] = True
        unknown = client.post("/teachers/request-link?lang=bg", data={"email": "missing@example.invalid"})
        assert unknown.status_code == 200
        assert unknown.data == disabled.data
        assert send.call_count == 0

        allowed = client.post("/teachers/request-link?lang=bg", data={"email": teacher.email})
        assert allowed.status_code == 200
        assert allowed.data == unknown.data
        assert send.call_count == 1
        assert send.call_args.kwargs["require_actual_delivery"] is True
        assert SchoolTeacherAccessToken.query.filter_by(teacher_id=teacher.id).count() == 1



def test_teacher_self_service_blocks_ambiguous_school_identity(client, session):
    a = Structure(name="School A", slug="self-school-a")
    b = Structure(name="School B", slug="self-school-b")
    session.add_all([a, b])
    session.flush()
    for school in (a, b):
        classroom = SchoolClass(structure_id=school.id, name="A")
        teacher = SchoolTeacher(structure_id=school.id, email="shared@example.invalid",
                                display_name="Teacher", is_active=True)
        session.add_all([classroom, teacher])
        session.flush()
        session.add(SchoolTeacherClassGrant(
            structure_id=school.id, teacher_id=teacher.id, class_id=classroom.id))
    session.commit()
    client.application.config.update(
        SCHOOL_TEACHER_INVITATIONS_ENABLED=True,
        SCHOOL_TEACHER_EMAIL_ALLOWLIST="shared@example.invalid",
        WTF_CSRF_ENABLED=False,
    )
    with patch("backend.mail_service.send_notification_email") as send:
        assert client.post("/teachers/request-link?lang=fr",
                           data={"email": "shared@example.invalid"}).status_code == 200
        send.assert_not_called()

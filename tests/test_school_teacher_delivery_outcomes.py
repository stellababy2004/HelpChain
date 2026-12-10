import pytest
from unittest.mock import patch

from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import (
    SchoolTeacher,
    SchoolTeacherClassGrant,
    SchoolTeacherAccessToken,
)


@pytest.mark.parametrize(
    "outcome,should_remain_valid",
    [
        ("accepted", True),
        ("not_accepted", False),
        ("ambiguous", True),
    ],
)
def test_teacher_link_delivery_outcome(client, session, outcome, should_remain_valid):
    school = Structure(
        name="Teacher delivery test",
        slug=f"teacher-delivery-{outcome.replace('_', '-')}",
    )
    session.add(school)
    session.flush()

    classroom = SchoolClass(structure_id=school.id, name="A")
    teacher = SchoolTeacher(
        structure_id=school.id,
        email="teacher@example.invalid",
        display_name="Test Teacher",
        is_active=True,
    )
    session.add_all([classroom, teacher])
    session.flush()
    session.add(
        SchoolTeacherClassGrant(
            structure_id=school.id,
            teacher_id=teacher.id,
            class_id=classroom.id,
        )
    )
    session.commit()

    client.application.config.update(
        SCHOOL_TEACHER_INVITATIONS_ENABLED=True,
        SCHOOL_TEACHER_EMAIL_ALLOWLIST=teacher.email,
        WTF_CSRF_ENABLED=False,
    )

    with patch(
        "backend.mail_service.send_notification_email",
        return_value=outcome,
    ) as send:
        response = client.post(
            "/teachers/request-link?lang=bg",
            data={"email": teacher.email},
        )

    assert response.status_code == 200
    assert send.call_count == 1
    assert send.call_args.kwargs["structured_result"] is True

    token = SchoolTeacherAccessToken.query.filter_by(teacher_id=teacher.id).one()

    assert (token.used_at is None) is should_remain_valid

from datetime import timedelta
from backend.models import Structure
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherAccessToken
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token, consume_teacher_token, utc_now


def test_teacher_tokens_are_one_use_and_inactive_denied(session):
    a = Structure(name="Auth teacher A", slug="auth-teacher-a")
    b = Structure(name="Auth teacher B", slug="auth-teacher-b")
    session.add_all([a, b])
    session.flush()
    teacher = SchoolTeacher(structure_id=a.id, email="teacher-auth@test.invalid", display_name="Test")
    session.add(teacher)
    session.commit()
    assert issue_teacher_token(structure_id=a.id, teacher_id=teacher.id) is None
    teacher.is_active = True
    session.commit()
    assert issue_teacher_token(structure_id=b.id, teacher_id=teacher.id) is None
    token = issue_teacher_token(structure_id=a.id, teacher_id=teacher.id)
    assert token
    row = SchoolTeacherAccessToken.query.one()
    assert token != row.token_hash
    assert consume_teacher_token("invalid") is None
    assert teacher.last_login_at is None
    assert consume_teacher_token(token).id == teacher.id
    session.refresh(teacher)
    first_login = teacher.last_login_at
    assert first_login is not None
    assert consume_teacher_token(token) is None
    session.refresh(teacher)
    assert teacher.last_login_at == first_login
    token2 = issue_teacher_token(structure_id=a.id, teacher_id=teacher.id)
    row2 = SchoolTeacherAccessToken.query.filter_by(token_hash=__import__("hashlib").sha256(token2.encode()).hexdigest()).one()
    row2.expires_at = utc_now() - timedelta(seconds=1)
    session.commit()
    assert consume_teacher_token(token2) is None
    token3 = issue_teacher_token(structure_id=a.id, teacher_id=teacher.id)
    teacher.is_active = False
    session.commit()
    assert consume_teacher_token(token3) is None
    session.refresh(teacher)
    assert teacher.last_login_at == first_login
    assert teacher.last_invitation_sent_at is None

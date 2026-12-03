from backend.models import Structure
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_creates_only_own_class_draft(client, session):
    school = Structure(name="Draft teacher A", slug="draft-teacher-a")
    other = Structure(name="Draft teacher B", slug="draft-teacher-b")
    session.add_all([school, other])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Own")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    foreign = SchoolClass(structure_id=other.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="draft-teacher@example.invalid", display_name="Teacher", is_active=True)
    session.add_all([own, denied, foreign, teacher])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    session.commit()
    data = {"title": "Test lesson", "subject": "Reading", "lesson_date": "2026-12-03", "summary": "Example"}
    assert client.post(f"/teachers/classes/{own.id}/lessons/create", data=data).status_code == 303
    assert SchoolLesson.query.count() == 0
    raw = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + raw).status_code == 303
    assert client.post(f"/teachers/classes/{denied.id}/lessons/create", data=data).status_code == 404
    assert client.post(f"/teachers/classes/{foreign.id}/lessons/create", data=data).status_code == 404
    assert SchoolLesson.query.count() == 0
    assert client.post(f"/teachers/classes/{own.id}/lessons/create", data=data).status_code == 303
    lesson = SchoolLesson.query.one()
    assert lesson.structure_id == school.id
    assert lesson.class_id == own.id
    assert lesson.created_by_teacher_id == teacher.id
    assert lesson.created_by_admin_id is None
    assert lesson.published_at is None
    teacher.is_active = False
    session.commit()
    assert client.post(f"/teachers/classes/{own.id}/lessons/create", data=data).status_code == 403
    assert SchoolLesson.query.count() == 1

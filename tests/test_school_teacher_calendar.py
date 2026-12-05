"""Teacher calendar shows authorized classes and hides other teachers' drafts."""
from datetime import date, datetime, timezone

from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_calendar_scopes_lessons_and_month(client, session):
    school = Structure(name="Calendar school", slug="calendar-school")
    foreign_school = Structure(name="Calendar foreign", slug="calendar-foreign")
    session.add_all([school, foreign_school])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Allowed")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    foreign = SchoolClass(structure_id=foreign_school.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="calendar@example.invalid",
                            display_name="Calendar teacher", is_active=True)
    colleague = SchoolTeacher(structure_id=school.id, email="othercalendar@example.invalid",
                              display_name="Other", is_active=True)
    session.add_all([own, denied, foreign, teacher, colleague])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    for title, structure, classroom, author, published, day in [
        ("MyDraftVisible", school, own, teacher, False, 6),
        ("ColleagueDraftHidden", school, own, colleague, False, 6),
        ("PublishedVisible", school, own, colleague, True, 7),
        ("DeniedHidden", school, denied, teacher, True, 7),
        ("ForeignHidden", foreign_school, foreign, teacher, True, 7),
        ("OtherMonthHidden", school, own, teacher, True, 0),
    ]:
        session.add(SchoolLesson(
            structure_id=structure.id, class_id=classroom.id, created_by_teacher_id=author.id,
            title=title, subject="Test", lesson_date=date(2026, 12, day) if day else date(2027, 1, 1),
            published_at=datetime.now(timezone.utc) if published else None,
        ))
    session.commit()
    assert client.get("/teachers/calendar?month=2026-12").status_code == 303
    token = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + token).status_code == 303
    for language in ("bg", "fr"):
        response = client.get("/teachers/calendar?month=2026-12&lang=" + language)
        assert response.status_code == 200
        body = response.get_data(as_text=True)
        for visible in ("MyDraftVisible", "PublishedVisible"):
            assert visible in body
        for hidden in ("ColleagueDraftHidden", "DeniedHidden", "ForeignHidden", "OtherMonthHidden"):
            assert hidden not in body
    for invalid in ("2026-13", "2026-12-01", "oops", "1999-12"):
        assert client.get("/teachers/calendar?month=" + invalid).status_code == 400

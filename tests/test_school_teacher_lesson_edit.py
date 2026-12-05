"""Only a lesson's author may edit their unpublished draft."""
from datetime import date, datetime, timezone

from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_edit_draft_only(client, session):
    school = Structure(name="Edit school", slug="edit-school")
    other_school = Structure(name="Edit foreign", slug="edit-foreign")
    session.add_all([school, other_school])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Own")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    foreign = SchoolClass(structure_id=other_school.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="editor@example.invalid",
                            display_name="Editor", is_active=True)
    colleague = SchoolTeacher(structure_id=school.id, email="colleague@example.invalid",
                              display_name="Colleague", is_active=True)
    session.add_all([own, denied, foreign, teacher, colleague])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    session.flush()
    draft = SchoolLesson(structure_id=school.id, class_id=own.id, created_by_teacher_id=teacher.id,
                         title="Original", subject="BG", lesson_date=date(2026, 12, 5))
    published = SchoolLesson(structure_id=school.id, class_id=own.id, created_by_teacher_id=teacher.id,
                             title="Published", subject="BG", lesson_date=date(2026, 12, 5),
                             published_at=datetime.now(timezone.utc))
    other_author = SchoolLesson(structure_id=school.id, class_id=own.id, created_by_teacher_id=colleague.id,
                                title="Colleague", subject="BG", lesson_date=date(2026, 12, 5))
    denied_lesson = SchoolLesson(structure_id=school.id, class_id=denied.id, created_by_teacher_id=teacher.id,
                                 title="Denied", subject="BG", lesson_date=date(2026, 12, 5))
    session.add_all([draft, published, other_author, denied_lesson])
    session.commit()
    form = {"title": "Updated", "subject": "Math", "lesson_date": "2026-12-06",
            "summary": "New summary", "homework": "New homework"}
    path = lambda c, l: f"/teachers/classes/{c}/lessons/{l}/edit"
    assert client.post(path(own.id, draft.id), data=form).status_code == 303
    raw = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + raw).status_code == 303
    page = client.get(f"/teachers/classes/{own.id}?lang=bg")
    assert b"edit" in page.data
    assert client.post(path(own.id, draft.id), data=form).status_code == 303
    session.refresh(draft)
    assert (draft.title, draft.subject, draft.summary, draft.homework) == (
        "Updated", "Math", "New summary", "New homework")
    assert draft.lesson_date == date(2026, 12, 6)
    assert client.post(path(own.id, published.id), data=form).status_code == 404
    assert client.post(path(own.id, other_author.id), data=form).status_code == 404
    assert client.post(path(denied.id, denied_lesson.id), data=form).status_code == 404
    assert client.post(path(own.id, draft.id), data={**form, "title": ""}).status_code == 400
    assert client.post(path(own.id, draft.id), data={**form, "lesson_date": "bad"}).status_code == 400
    session.refresh(draft)
    assert draft.title == "Updated"

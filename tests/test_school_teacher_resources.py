from backend.models import Structure
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson, SchoolLessonResource
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_resource_scoped_and_https_only(client, session):
    school = Structure(name="Resource school", slug="resource-school")
    other = Structure(name="Other resource school", slug="other-resource-school")
    session.add_all([school, other])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Own resource class")
    foreign = SchoolClass(structure_id=other.id, name="Foreign resource class")
    teacher = SchoolTeacher(structure_id=school.id, email="resource@example.invalid", display_name="Resource Teacher", is_active=True)
    session.add_all([own, foreign, teacher])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    lesson = SchoolLesson(structure_id=school.id, class_id=own.id, created_by_teacher_id=teacher.id,
                          subject="Math", title="Resource lesson", lesson_date=__import__("datetime").date(2026, 12, 3))
    session.add(lesson)
    session.commit()
    route = f"/teachers/classes/{own.id}/lessons/{lesson.id}/resources/create"
    good = {"label": "Worksheet", "resource_url": "https://example.org/worksheet.pdf"}
    assert client.post(route, data=good).status_code == 303
    assert SchoolLessonResource.query.count() == 0
    token = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + token).status_code == 303
    for url in ["javascript:alert(1)", "http://example.org", "https://user:pass@example.org/file", "file:///etc/passwd"]:
        assert client.post(route, data={"label": "Bad", "resource_url": url}).status_code == 400
    assert client.post(f"/teachers/classes/{foreign.id}/lessons/{lesson.id}/resources/create", data=good).status_code == 404
    assert client.post(route, data=good).status_code == 303
    assert SchoolLessonResource.query.count() == 1
    assert "Worksheet" in client.get(f"/teachers/classes/{own.id}").get_data(as_text=True)
    teacher.is_active = False
    session.commit()
    assert client.post(route, data=good).status_code == 403

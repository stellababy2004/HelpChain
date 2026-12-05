"""Parent preview is teacher-scoped, published-only and not parent impersonation."""
from datetime import date, datetime, timezone

from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_parent_preview_isolated(client, session):
    school = Structure(name="Preview school", slug="preview-school")
    other = Structure(name="Preview other", slug="preview-other")
    session.add_all([school, other])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Own")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    foreign = SchoolClass(structure_id=other.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="preview@example.invalid",
                            display_name="Preview teacher", is_active=True)
    session.add_all([own, denied, foreign, teacher])
    session.flush()
    session.add(SchoolTeacherClassGrant(
        structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    for title, s, classroom, published in [
        ("PublishedVisible", school, own, True),
        ("DraftHidden", school, own, False),
        ("DeniedHidden", school, denied, True),
        ("ForeignHidden", other, foreign, True),
    ]:
        session.add(SchoolLesson(
            structure_id=s.id, class_id=classroom.id, created_by_teacher_id=teacher.id,
            title=title, subject="Test", lesson_date=date(2026, 12, 5),
            published_at=datetime.now(timezone.utc) if published else None,
        ))
    session.commit()
    url = lambda class_id: f"/teachers/classes/{class_id}/parent-preview?lang=bg"
    assert client.get(url(own.id)).status_code == 303
    token = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + token).status_code == 303
    response = client.get(url(own.id))
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    assert "noindex" in response.headers["X-Robots-Tag"]
    body = response.get_data(as_text=True)
    assert "PublishedVisible" in body
    for hidden in ("DraftHidden", "DeniedHidden", "ForeignHidden"):
        assert hidden not in body
    assert "Преглед като родител" in body
    assert client.get(url(denied.id)).status_code == 404
    assert client.get(url(foreign.id)).status_code == 404
    assert client.get(f"/teachers/classes/{own.id}/parent-preview?lang=fr").status_code == 200
    assert client.get("/parents/lessons").status_code == 303

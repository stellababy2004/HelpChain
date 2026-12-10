from datetime import date
from backend.models import Structure
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_publish_only_own_draft_in_granted_class(client, session):
    school = Structure(name="Publish school", slug="publish-school")
    other = Structure(name="Foreign publish school", slug="foreign-publish-school")
    session.add_all([school, other])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Own")
    ungranted = SchoolClass(structure_id=school.id, name="Not granted")
    foreign = SchoolClass(structure_id=other.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="publish-teacher@test.invalid", display_name="Author", is_active=True)
    colleague = SchoolTeacher(structure_id=school.id, email="publish-other@test.invalid", display_name="Colleague", is_active=True)
    session.add_all([own, ungranted, foreign, teacher, colleague])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    session.flush()
    def lesson(school_id, class_id, author):
        return SchoolLesson(structure_id=school_id, class_id=class_id,
                            created_by_teacher_id=author, created_by_admin_id=None,
                            title="Test", subject="Reading", lesson_date=date(2026, 12, 3))
    allowed = lesson(school.id, own.id, teacher.id)
    other_author = lesson(school.id, own.id, colleague.id)
    denied = lesson(school.id, ungranted.id, teacher.id)
    cross_tenant = lesson(other.id, foreign.id, teacher.id)
    session.add_all([allowed, other_author, denied, cross_tenant])
    session.commit()
    def publish(cls, item):
        return client.post(f"/teachers/classes/{cls.id}/lessons/{item.id}/publish").status_code
    assert publish(own, allowed) == 303
    assert allowed.published_at is None
    token = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + token).status_code == 303
    assert publish(own, other_author) == 404
    assert publish(ungranted, denied) == 404
    assert publish(foreign, cross_tenant) == 404
    assert publish(own, allowed) == 303
    assert allowed.published_at is not None
    published_at = allowed.published_at
    assert publish(own, allowed) == 303
    assert allowed.published_at == published_at
    assert other_author.published_at is None
    assert denied.published_at is None
    assert cross_tenant.published_at is None
    teacher.is_active = False
    session.commit()
    assert publish(own, allowed) == 403

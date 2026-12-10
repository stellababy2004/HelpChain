"""Authenticated BG/FR screen smoke tests on isolated pytest database only."""
from backend.models import Structure
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.models.school_class_membership import SchoolClassParentMembership
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_authenticated_teacher_and_parent_bilingual_screens(app, client, session):
    school = Structure(name="Synthetic bilingual school", slug="synthetic-bilingual-school")
    session.add(school)
    session.flush()
    classroom = SchoolClass(structure_id=school.id, name="Клас 3А")
    teacher = SchoolTeacher(structure_id=school.id, email="teacher-bilingual@example.invalid",
                            display_name="Test Teacher", is_active=True)
    parent = ParentContact(structure_id=school.id, email="parent-bilingual@example.invalid",
                           preferred_locale="bg", is_active=True)
    session.add_all([classroom, teacher, parent])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id,
                                        class_id=classroom.id))
    session.add(SchoolClassParentMembership(structure_id=school.id, class_id=classroom.id,
                                            parent_contact_id=parent.id))
    session.commit()
    raw = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + raw).status_code == 303
    for lang, expected in (("bg", "Моите класове"), ("fr", "Mes classes")):
        home = client.get("/teachers/home?lang=" + lang)
        assert home.status_code == 200
        assert expected.encode() in home.data
        assert f"lang={lang}".encode() in home.data
        detail = client.get(f"/teachers/classes/{classroom.id}?lang={lang}")
        assert detail.status_code == 200
        assert "Клас 3А".encode() in detail.data
    with client.session_transaction() as state:
        state.update({"parent_contact_id": parent.id, "parent_structure_id": school.id,
                      "parent_authenticated": True})
    for lang in ("bg", "fr"):
        response = client.get("/parents/home?lang=" + lang)
        assert response.status_code == 200
        assert "Synthetic bilingual school".encode() in response.data
    assert client.get("/teachers/welcome?lang=fr").status_code == 200

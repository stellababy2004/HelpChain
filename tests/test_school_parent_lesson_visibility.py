from datetime import date, datetime, timezone
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.models.school_class_membership import SchoolClassParentMembership


def test_parent_only_sees_published_lessons_from_own_classes(client, session):
    school = Structure(name="Visibility School", slug="visibility-school")
    other_school = Structure(name="Foreign Visibility School", slug="foreign-visibility-school")
    session.add_all([school, other_school])
    session.flush()
    admin = AdminUser(username="visibility-admin", email="visibility-admin@test.local",
                      password_hash="x", role="admin", structure_id=school.id, is_active=True)
    own = SchoolClass(structure_id=school.id, name="Own Class")
    other = SchoolClass(structure_id=school.id, name="Other Class")
    foreign = SchoolClass(structure_id=other_school.id, name="Foreign Class")
    parent = ParentContact(structure_id=school.id, email="parent-visibility@test.local", preferred_locale="bg")
    unassigned = ParentContact(structure_id=school.id, email="unassigned-visibility@test.local", preferred_locale="bg")
    session.add_all([admin, own, other, foreign, parent, unassigned])
    session.flush()
    session.add(SchoolClassParentMembership(structure_id=school.id, class_id=own.id, parent_contact_id=parent.id))
    now = datetime.now(timezone.utc)
    for cls, structure, title, published in [
        (own, school, "Visible published lesson", now),
        (own, school, "Hidden draft lesson", None),
        (other, school, "Other class private lesson", now),
        (foreign, other_school, "Other school private lesson", now),
    ]:
        session.add(SchoolLesson(structure_id=structure.id, class_id=cls.id, created_by_admin_id=admin.id,
                                 subject="Test", title=title, homework="Homework for " + title, lesson_date=date(2026, 12, 3), published_at=published))
    session.add(SchoolLesson(structure_id=school.id, class_id=own.id, created_by_admin_id=admin.id, subject="Test", title="Lesson without homework", lesson_date=date(2026, 12, 3), published_at=now))
    session.commit()
    assert client.get("/parents/lessons").status_code in (302, 303)
    with client.session_transaction() as state:
        state["parent_contact_id"] = parent.id
        state["parent_structure_id"] = school.id
        state["parent_authenticated"] = True
    result = client.get("/parents/lessons")
    assert result.status_code == 200
    html = result.get_data(as_text=True)
    assert "Visible published lesson" in html
    assert "Hidden draft lesson" not in html
    assert "Other class private lesson" not in html
    assert "Other school private lesson" not in html
    homework = client.get("/parents/lessons?view=homework")
    assert homework.status_code == 200
    homework_html = homework.get_data(as_text=True)
    assert "Homework for Visible published lesson" in homework_html
    assert "Lesson without homework" not in homework_html
    assert "Hidden draft lesson" not in homework_html
    assert "Other class private lesson" not in homework_html
    assert "Other school private lesson" not in homework_html
    with client.session_transaction() as state:
        state["parent_contact_id"] = unassigned.id
    html = client.get("/parents/lessons").get_data(as_text=True)
    assert "Visible published lesson" not in html

    assert 'Homework for Visible published lesson' not in client.get('/parents/lessons?view=homework').get_data(as_text=True)

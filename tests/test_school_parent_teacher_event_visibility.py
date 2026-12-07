from datetime import datetime, timezone
from backend.models import Structure
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_class_membership import (
    SchoolClassParentMembership,
)
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher
from backend.helpchain_backend.src.models.school_teacher_event import (
    SchoolTeacherClassEvent,
)


def test_parent_teacher_events_class_and_tenant_isolation(client, session):
    school = Structure(name="Event school", slug="event-school")
    foreign_school = Structure(name="Foreign event school", slug="foreign-event-school")
    session.add_all([school, foreign_school])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Own")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    foreign = SchoolClass(structure_id=foreign_school.id, name="Foreign")
    parent = ParentContact(
        structure_id=school.id, email="event-parent@test.local", preferred_locale="bg"
    )
    unassigned = ParentContact(
        structure_id=school.id, email="event-other@test.local", preferred_locale="bg"
    )
    teacher = SchoolTeacher(
        structure_id=school.id,
        email="event-teacher@test.local",
        display_name="Teacher",
        is_active=True,
    )
    foreign_teacher = SchoolTeacher(
        structure_id=foreign_school.id,
        email="event-foreign@test.local",
        display_name="Foreign",
        is_active=True,
    )
    session.add_all(
        [own, denied, foreign, parent, unassigned, teacher, foreign_teacher]
    )
    session.flush()
    session.add(
        SchoolClassParentMembership(
            structure_id=school.id, class_id=own.id, parent_contact_id=parent.id
        )
    )
    for title, structure, classroom, author in [
        ("VisibleClassEvent", school, own, teacher),
        ("HiddenOtherClassEvent", school, denied, teacher),
        ("HiddenForeignTenantEvent", foreign_school, foreign, foreign_teacher),
    ]:
        session.add(
            SchoolTeacherClassEvent(
                structure_id=structure.id,
                class_id=classroom.id,
                created_by_teacher_id=author.id,
                title=title,
                kind="holiday",
                starts_at=datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc),
            )
        )
    session.commit()
    assert client.get("/parents/home").status_code == 303
    with client.session_transaction() as state:
        state["parent_contact_id"] = parent.id
        state["parent_structure_id"] = school.id
        state["parent_authenticated"] = True
    response = client.get("/parents/home")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "VisibleClassEvent" in html
    assert "HiddenOtherClassEvent" not in html
    assert "HiddenForeignTenantEvent" not in html
    assert 'class="number">1</span>' in html
    with client.session_transaction() as state:
        state["parent_contact_id"] = unassigned.id
    html = client.get("/parents/home").get_data(as_text=True)
    assert "VisibleClassEvent" not in html

"""Admin event visibility is restricted by school, class grants, and recipients."""

from datetime import datetime, timezone

from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import (
    EventRecipient,
    ParentContact,
    SchoolEvent,
    SchoolEventClass,
)
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_class_membership import (
    SchoolClassParentMembership,
)
from backend.helpchain_backend.src.models.school_teacher import (
    SchoolTeacher,
    SchoolTeacherClassGrant,
)
from backend.helpchain_backend.src.services.school_teacher_auth import (
    issue_teacher_token,
)


def test_admin_school_and_class_audiences(client, session):
    school = Structure(name="Scoped school", slug="scoped-school")
    foreign = Structure(name="Other school", slug="other-school")
    session.add_all([school, foreign])
    session.flush()
    admin = AdminUser(
        username="scope-admin",
        email="scope-admin@test.local",
        password_hash="x",
        role="admin",
        structure=school,
    )
    own = SchoolClass(structure_id=school.id, name="Own")
    other = SchoolClass(structure_id=school.id, name="Other")
    outside = SchoolClass(structure_id=foreign.id, name="Outside")
    parent = ParentContact(structure_id=school.id, email="scope-parent@test.local")
    other_parent = ParentContact(structure_id=school.id, email="scope-other@test.local")
    teacher = SchoolTeacher(
        structure_id=school.id,
        email="scope-teacher@test.local",
        display_name="Scope teacher",
        is_active=True,
    )
    session.add_all([admin, own, other, outside, parent, other_parent, teacher])
    session.flush()
    session.add_all(
        [
            SchoolClassParentMembership(
                structure_id=school.id, class_id=own.id, parent_contact_id=parent.id
            ),
            SchoolClassParentMembership(
                structure_id=school.id,
                class_id=other.id,
                parent_contact_id=other_parent.id,
            ),
            SchoolTeacherClassGrant(
                structure_id=school.id, teacher_id=teacher.id, class_id=own.id
            ),
        ]
    )
    now = datetime(2026, 12, 20, 9, 30, tzinfo=timezone.utc)
    school_event = SchoolEvent(
        structure_id=school.id,
        created_by_admin_id=admin.id,
        title="AllSchool",
        audience_scope="school",
        starts_at=now,
    )
    own_event = SchoolEvent(
        structure_id=school.id,
        created_by_admin_id=admin.id,
        title="OwnClass",
        audience_scope="classes",
        starts_at=now,
    )
    other_event = SchoolEvent(
        structure_id=school.id,
        created_by_admin_id=admin.id,
        title="OtherClass",
        audience_scope="classes",
        starts_at=now,
    )
    legacy_event = SchoolEvent(
        structure_id=school.id,
        created_by_admin_id=admin.id,
        title="LegacyPrivate",
        starts_at=now,
    )
    session.add_all([school_event, own_event, other_event, legacy_event])
    session.flush()
    session.add_all(
        [
            SchoolEventClass(
                structure_id=school.id, event_id=own_event.id, class_id=own.id
            ),
            SchoolEventClass(
                structure_id=school.id, event_id=other_event.id, class_id=other.id
            ),
            EventRecipient(event_id=school_event.id, parent_contact_id=parent.id),
            EventRecipient(event_id=school_event.id, parent_contact_id=other_parent.id),
            EventRecipient(event_id=own_event.id, parent_contact_id=parent.id),
            EventRecipient(event_id=other_event.id, parent_contact_id=other_parent.id),
            EventRecipient(event_id=legacy_event.id, parent_contact_id=other_parent.id),
        ]
    )
    session.commit()
    token = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + token).status_code == 303
    page = client.get("/teachers/calendar?month=2026-12").get_data(as_text=True)
    assert "AllSchool" in page and "OwnClass" in page
    assert "OtherClass" not in page and "LegacyPrivate" not in page
    with client.session_transaction() as state:
        state["parent_contact_id"] = parent.id
        state["parent_structure_id"] = school.id
        state["parent_authenticated"] = True
    page = client.get("/parents/home").get_data(as_text=True)
    assert "AllSchool" in page and "OwnClass" in page
    assert "OtherClass" not in page and "LegacyPrivate" not in page
    assert "20.12.2026" in page and "10:30" in page
    # Revocation must hide the event and prevent RSVP despite an old recipient row.
    membership = SchoolClassParentMembership.query.filter_by(
        structure_id=school.id, class_id=own.id, parent_contact_id=parent.id
    ).one()
    session.delete(membership)
    session.commit()
    page = client.get("/parents/home").get_data(as_text=True)
    assert "AllSchool" in page and "OwnClass" not in page
    assert (
        client.post(
            f"/parents/events/{own_event.id}/rsvp", data={"response": "yes"}
        ).status_code
        == 404
    )

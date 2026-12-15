"""Admin event creation applies school and class scopes server-side."""

from datetime import timedelta

from backend.models import AdminUser, Structure, utc_now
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


def test_admin_create_scoped_events(client, session, app, monkeypatch):
    school = Structure(name="Creator school", slug="creator-school")
    foreign = Structure(name="Foreign school", slug="creator-foreign")
    session.add_all([school, foreign])
    session.flush()
    admin = AdminUser(
        username="creator-admin",
        email="creator-admin@test.local",
        password_hash="x",
        role="admin",
        structure=school,
    )
    own = SchoolClass(structure_id=school.id, name="Own")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    outside = SchoolClass(structure_id=foreign.id, name="Outside")
    parent = ParentContact(structure_id=school.id, email="creator-parent@test.local")
    denied_parent = ParentContact(
        structure_id=school.id, email="creator-denied@test.local"
    )
    session.add_all([admin, own, denied, outside, parent, denied_parent])
    session.flush()
    session.add(
        SchoolClassParentMembership(
            structure_id=school.id, class_id=own.id, parent_contact_id=parent.id
        )
    )
    session.commit()
    with client.session_transaction() as state:
        state["_user_id"] = str(admin.id)
        state["user_id"] = admin.id
        state["admin_id"] = admin.id
        state["role"] = "admin"
        state["admin_logged_in"] = True
        state["admin_auth_version"] = admin.auth_version
        state["is_authenticated"] = True
        state["is_admin"] = True
        state[app.config.get("MFA_SESSION_KEY", "mfa_ok")] = True
        state["mfa_ok_until"] = (utc_now() + timedelta(minutes=30)).isoformat()
        state["admin_mfa_last_verified"] = 4102444800
        state["admin_mfa_user_id"] = admin.id
    monkeypatch.setattr(
        "backend.helpchain_backend.src.services.parent_email_notifications.notify_parent_contacts",
        lambda *args, **kwargs: None,
    )
    url = "/admin/parent-communications/events"
    form = {
        "title": "SchoolMeeting",
        "starts_at": "2026-12-20T10:30",
        "audience_scope": "school",
    }
    assert client.post(url, data=form).status_code == 303
    event = SchoolEvent.query.filter_by(title="SchoolMeeting").one()
    assert event.audience_scope == "school" and event.starts_at.hour == 9
    assert EventRecipient.query.filter_by(event_id=event.id).count() == 2
    form = {
        "title": "ClassMeeting",
        "starts_at": "2026-12-20T10:30",
        "audience_scope": "classes",
        "class_id": str(own.id),
    }
    assert client.post(url, data=form).status_code == 303
    event = SchoolEvent.query.filter_by(title="ClassMeeting").one()
    assert (
        SchoolEventClass.query.filter_by(event_id=event.id, class_id=own.id).count()
        == 1
    )
    assert (
        EventRecipient.query.filter_by(event_id=event.id).one().parent_contact_id
        == parent.id
    )
    assert (
        client.post(
            url, data={**form, "title": "Forbidden", "class_id": str(outside.id)}
        ).status_code
        == 400
    )
    assert SchoolEvent.query.filter_by(title="Forbidden").count() == 0

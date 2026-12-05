"""Teacher calendar events are isolated by grant, school, and valid input."""
from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_teacher_event import SchoolTeacherClassEvent
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_events_scoped_and_validated(client, session):
    school = Structure(name="Event school", slug="event-school")
    foreign_school = Structure(name="Event foreign", slug="event-foreign")
    session.add_all([school, foreign_school])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Allowed")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    foreign = SchoolClass(structure_id=foreign_school.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="events@example.invalid",
                            display_name="Event teacher", is_active=True)
    session.add_all([own, denied, foreign, teacher])
    session.flush()
    session.add(SchoolTeacherClassGrant(
        structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    session.commit()
    url = lambda cid: f"/teachers/classes/{cid}/events/create"
    form = {"title": "Math exam", "kind": "exam", "starts_at": "2026-12-10T10:00:00+01:00"}
    assert client.post(url(own.id), data=form).status_code == 303
    token = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + token).status_code == 303
    assert client.post(url(own.id), data=form).status_code == 303
    event = SchoolTeacherClassEvent.query.filter_by(structure_id=school.id).one()
    assert event.class_id == own.id
    assert event.starts_at.hour == 9
    response = client.get("/teachers/calendar?month=2026-12&lang=bg")
    assert response.status_code == 200
    assert "Math exam" in response.get_data(as_text=True)
    for cid in (denied.id, foreign.id):
        assert client.post(url(cid), data=form).status_code == 404
    for changes in ({"kind": "invalid"}, {"title": ""}, {"starts_at": "2026-12-10T10:00:00"}):
        assert client.post(url(own.id), data={**form, **changes}).status_code == 400
    assert SchoolTeacherClassEvent.query.count() == 1

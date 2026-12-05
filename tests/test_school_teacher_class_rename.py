"""Class rename requires an explicit grant and cannot collide within a school."""
from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_rename_authorization_validation_and_uniqueness(client, session):
    school = Structure(name="Rename school", slug="rename-school")
    other = Structure(name="Rename foreign", slug="rename-foreign")
    session.add_all([school, other])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Own")
    denied = SchoolClass(structure_id=school.id, name="Denied")
    foreign = SchoolClass(structure_id=other.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="rename@example.invalid",
                            display_name="Renamer", is_active=True)
    session.add_all([own, denied, foreign, teacher])
    session.flush()
    session.add(SchoolTeacherClassGrant(
        structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    session.commit()
    url = lambda class_id: f"/teachers/classes/{class_id}/rename"
    assert client.post(url(own.id), data={"name": "New"}).status_code == 303
    token = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + token).status_code == 303
    assert client.post(url(own.id), data={"name": " New "}).status_code == 303
    session.refresh(own)
    assert own.name == "New"
    assert client.post(url(own.id), data={"name": "Denied"}).status_code == 409
    assert client.post(url(own.id), data={"name": " "}).status_code == 400
    assert client.post(url(own.id), data={"name": "X" * 121}).status_code == 400
    assert client.post(url(own.id), data={"name": "Bad\nName"}).status_code == 400
    assert client.post(url(denied.id), data={"name": "Hijacked"}).status_code == 404
    assert client.post(url(foreign.id), data={"name": "Hijacked"}).status_code == 404
    session.refresh(own)
    session.refresh(denied)
    session.refresh(foreign)
    assert (own.name, denied.name, foreign.name) == ("New", "Denied", "Foreign")
    assert b'name="name"' in client.get(f"/teachers/classes/{own.id}").data

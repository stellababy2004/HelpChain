from backend.models import Structure
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.services.school_teacher_auth import issue_teacher_token


def test_teacher_portal_login_and_class_isolation(client, session):
    school = Structure(name="Teacher portal school", slug="teacher-portal-school")
    other = Structure(name="Other teacher portal school", slug="other-teacher-portal-school")
    session.add_all([school, other])
    session.flush()
    own = SchoolClass(structure_id=school.id, name="Assigned")
    denied = SchoolClass(structure_id=school.id, name="Unassigned")
    foreign = SchoolClass(structure_id=other.id, name="Foreign")
    teacher = SchoolTeacher(structure_id=school.id, email="teacher-portal@example.invalid",
                            display_name="Test Teacher", is_active=True)
    session.add_all([own, denied, foreign, teacher])
    session.flush()
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=own.id))
    session.commit()
    assert client.get("/teachers/home").status_code == 303
    assert client.get(f"/teachers/classes/{own.id}").status_code == 303
    assert client.get("/teachers/access/invalid").status_code == 403
    raw = issue_teacher_token(structure_id=school.id, teacher_id=teacher.id)
    assert client.get("/teachers/access/" + raw).status_code == 303
    assert client.get("/teachers/access/" + raw).status_code == 403
    assert client.get("/teachers/home").status_code == 200
    assert client.get(f"/teachers/classes/{own.id}").status_code == 200
    assert client.get(f"/teachers/classes/{denied.id}").status_code == 404
    assert client.get(f"/teachers/classes/{foreign.id}").status_code == 404
    teacher.is_active = False
    session.commit()
    assert client.get(f"/teachers/classes/{own.id}").status_code == 403

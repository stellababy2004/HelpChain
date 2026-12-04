"""Teacher provisioning is director-only and tenant-scoped."""
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from tests.test_school_lessons import _login


def test_director_teacher_provisioning_and_revoke(client, session):
    a = Structure(name="Director A", slug="director-school-a")
    b = Structure(name="Director B", slug="director-school-b")
    session.add_all([a, b])
    session.flush()
    admin = AdminUser(username="director-teacher-test", email="director-teacher@test.invalid",
                      password_hash="x", role="admin", structure_id=a.id, is_active=True)
    session.add(admin)
    own = SchoolClass(structure_id=a.id, name="A class")
    foreign = SchoolClass(structure_id=b.id, name="B class")
    session.add_all([own, foreign])
    session.commit()
    base = "/admin/parent-communications/lessons/teachers"
    _login(client, admin)
    assert client.post(base, data={"email": "t@test.invalid", "display_name": "T"}).status_code == 303
    teacher = SchoolTeacher.query.one()
    assert teacher.structure_id == a.id
    assert teacher.is_active is False
    assert client.post(base, data={"email": "t@test.invalid", "display_name": "T"}).status_code == 409
    assert client.post(base + "/grants", data={"teacher_id": teacher.id, "class_id": foreign.id}).status_code == 404
    assert SchoolTeacherClassGrant.query.count() == 0
    assert client.post(base + "/grants", data={"teacher_id": teacher.id, "class_id": own.id}).status_code == 303
    grant = SchoolTeacherClassGrant.query.one()
    assert grant.structure_id == a.id
    assert client.post(base + f"/grants/{grant.id}/revoke").status_code == 303
    assert SchoolTeacherClassGrant.query.count() == 0

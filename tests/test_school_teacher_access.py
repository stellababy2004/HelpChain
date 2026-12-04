from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.services.school_teacher_access import teacher_can_access_class


def test_teacher_grants_are_explicit_active_and_school_scoped(session):
    a = Structure(name="School A teacher auth", slug="school-a-teacher-auth")
    b = Structure(name="School B teacher auth", slug="school-b-teacher-auth")
    session.add_all([a, b])
    session.flush()
    a1 = SchoolClass(structure_id=a.id, name="A1")
    a2 = SchoolClass(structure_id=a.id, name="A2")
    b1 = SchoolClass(structure_id=b.id, name="B1")
    teacher = SchoolTeacher(structure_id=a.id, email="a-teacher@example.invalid", display_name="A Teacher")
    session.add_all([a1, a2, b1, teacher])
    session.flush()
    assert not teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=a1.id)
    session.add(SchoolTeacherClassGrant(structure_id=a.id, teacher_id=teacher.id, class_id=a1.id))
    session.commit()
    assert not teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=a1.id)
    teacher.is_active = True
    session.commit()
    assert teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=a1.id)
    assert not teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=a2.id)
    assert not teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=b1.id)
    assert not teacher_can_access_class(structure_id=b.id, teacher_id=teacher.id, class_id=a1.id)
    assert not teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=0)
    assert not teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=True)
    grant = SchoolTeacherClassGrant.query.filter_by(teacher_id=teacher.id, class_id=a1.id).one()
    session.delete(grant)
    session.commit()
    assert not teacher_can_access_class(structure_id=a.id, teacher_id=teacher.id, class_id=a1.id)

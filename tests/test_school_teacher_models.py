from backend.models import Structure
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant


def test_teacher_is_inactive_by_default_and_grants_are_school_scoped(session):
    school = Structure(name="Teacher test school", slug="teacher-test-school")
    other_school = Structure(name="Other teacher test school", slug="other-teacher-test-school")
    session.add_all([school, other_school])
    session.flush()
    own_class = SchoolClass(structure_id=school.id, name="1 A")
    other_class = SchoolClass(structure_id=other_school.id, name="1 B")
    teacher = SchoolTeacher(structure_id=school.id, email="teacher@example.invalid", display_name="Test Teacher")
    session.add_all([own_class, other_class, teacher])
    session.flush()
    assert teacher.is_active is False
    session.add(SchoolTeacherClassGrant(structure_id=school.id, teacher_id=teacher.id, class_id=own_class.id))
    session.commit()
    allowed = (SchoolTeacherClassGrant.query.join(SchoolTeacher, SchoolTeacher.id == SchoolTeacherClassGrant.teacher_id)
               .join(SchoolClass, SchoolClass.id == SchoolTeacherClassGrant.class_id)
               .filter(SchoolTeacherClassGrant.structure_id == school.id,
                       SchoolTeacher.structure_id == school.id,
                       SchoolClass.structure_id == school.id,
                       SchoolTeacher.is_active.is_(True)).all())
    assert allowed == []

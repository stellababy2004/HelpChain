"""Fail-closed teacher access checks, independent of admin or parent sessions.

Call only after a separately verified teacher authentication flow supplies identity.
"""
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherClassGrant
from backend.helpchain_backend.src.models.school_lessons import SchoolClass


def teacher_can_access_class(*, structure_id: int, teacher_id: int, class_id: int) -> bool:
    """Require active teacher, matching school, matching class, explicit grant."""
    if not all(type(value) is int and value > 0 for value in (structure_id, teacher_id, class_id)):
        return False
    teacher = SchoolTeacher.query.filter_by(
        id=teacher_id, structure_id=structure_id, is_active=True
    ).first()
    if teacher is None:
        return False
    school_class = SchoolClass.query.filter_by(id=class_id, structure_id=structure_id).first()
    if school_class is None:
        return False
    return SchoolTeacherClassGrant.query.filter_by(
        structure_id=structure_id, teacher_id=teacher_id, class_id=class_id
    ).first() is not None

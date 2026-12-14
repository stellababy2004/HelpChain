"""School gallery authorization; callers must authenticate the actor first."""

from backend.helpchain_backend.src.models.school_class_membership import (
    SchoolClassParentMembership,
)
from backend.helpchain_backend.src.models.school_lessons import SchoolClass
from backend.helpchain_backend.src.services.school_teacher_access import (
    teacher_can_access_class,
)


def valid_scope(album, structure_id):
    if (
        type(structure_id) is not int
        or structure_id <= 0
        or album.structure_id != structure_id
    ):
        return False
    return (
        album.class_id is None
        or SchoolClass.query.filter_by(
            id=album.class_id, structure_id=structure_id
        ).first()
        is not None
    )


def parent_can_view(album, contact):
    if not contact.is_active or contact.deleted_at is not None:
        return False
    if not valid_scope(album, contact.structure_id) or album.published_at is None:
        return False
    if album.class_id is None:
        return True
    return (
        SchoolClassParentMembership.query.filter_by(
            structure_id=contact.structure_id,
            class_id=album.class_id,
            parent_contact_id=contact.id,
        ).first()
        is not None
    )


def teacher_can_manage(album, teacher):
    return (
        teacher.is_active
        and valid_scope(album, teacher.structure_id)
        and album.created_by_teacher_id == teacher.id
        and album.class_id is not None
        and teacher_can_access_class(
            structure_id=teacher.structure_id,
            teacher_id=teacher.id,
            class_id=album.class_id,
        )
    )


def admin_can_manage(album, structure_id):
    # Only after existing admin role and tenant checks.
    return valid_scope(album, structure_id)

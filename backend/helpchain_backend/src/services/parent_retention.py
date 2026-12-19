"""Explicit, tenant-scoped cleanup for soft-deleted parent contacts."""
from backend.extensions import db

from ..models import ParentContact, utc_now


def _assert_consistent_links(ids, structure_id):
    from ..models.parent_communication import (
        AnnouncementRecipient,
        EventRecipient,
        ParentAccessToken,
        SchoolAnnouncement,
        SchoolEvent,
    )
    from ..models.school_class_membership import SchoolClassParentMembership
    from ..models.school_lesson_annotation import SchoolLessonAnnotation
    from ..models.school_lessons import SchoolClass
    from ..models.school_private_file import SchoolPrivateLessonFile

    # Lock every linked row and its owner before checking tenant consistency.
    # The parent FOR UPDATE lock prevents new foreign-key references.
    if db.session.get_bind().dialect.name == "postgresql":
        links = [
            ParentAccessToken.query,
            AnnouncementRecipient.query.join(SchoolAnnouncement),
            EventRecipient.query.join(SchoolEvent),
            SchoolClassParentMembership.query.join(SchoolClass),
            SchoolLessonAnnotation.query.join(SchoolPrivateLessonFile),
        ]
        for query in links:
            model = query.column_descriptions[0]["entity"]
            query.filter(model.parent_contact_id.in_(ids)).with_for_update().all()

    checks = [
        ParentAccessToken.query.filter(
            ParentAccessToken.parent_contact_id.in_(ids),
            ParentAccessToken.structure_id != structure_id,
        ),
        AnnouncementRecipient.query.join(SchoolAnnouncement).filter(
            AnnouncementRecipient.parent_contact_id.in_(ids),
            SchoolAnnouncement.structure_id != structure_id,
        ),
        EventRecipient.query.join(SchoolEvent).filter(
            EventRecipient.parent_contact_id.in_(ids),
            SchoolEvent.structure_id != structure_id,
        ),
        SchoolClassParentMembership.query.join(SchoolClass).filter(
            SchoolClassParentMembership.parent_contact_id.in_(ids),
            db.or_(SchoolClassParentMembership.structure_id != structure_id,
                   SchoolClass.structure_id != structure_id),
        ),
        SchoolLessonAnnotation.query.join(SchoolPrivateLessonFile).filter(
            SchoolLessonAnnotation.parent_contact_id.in_(ids),
            db.or_(SchoolLessonAnnotation.structure_id != structure_id,
                   SchoolPrivateLessonFile.structure_id != structure_id),
        ),
    ]
    if any(check.first() is not None for check in checks):
        raise ValueError("Inconsistent tenant links; retention refused")



def purge_expired_parent_contacts(now=None, *, structure_id: int, dry_run: bool = True, max_deletes: int = 25) -> int:
    """Count eligible contacts by default; deletion requires explicit opt-in."""
    if type(structure_id) is not int or structure_id <= 0:
        raise ValueError("A positive structure_id is required")
    if type(dry_run) is not bool:
        raise ValueError("dry_run must be a boolean")
    if type(max_deletes) is not int or not 1 <= max_deletes <= 100:
        raise ValueError("max_deletes must be between 1 and 100")
    cutoff = now or utc_now()
    query = ParentContact.query.filter(
        ParentContact.structure_id == structure_id,
        ParentContact.is_active.is_(False),
        ParentContact.deleted_at.isnot(None),
        ParentContact.retention_until.isnot(None),
        ParentContact.retention_until <= cutoff,
    )
    if dry_run:
        return query.count()
    try:
        if db.session.get_bind().dialect.name == "postgresql":
            db.session.execute(db.text("SET LOCAL lock_timeout = '5s'"))
        ids = [row.id for row in query.with_entities(ParentContact.id).order_by(ParentContact.id).limit(max_deletes + 1).with_for_update().all()]
        if len(ids) > max_deletes:
            raise ValueError("Deletion limit exceeded")
        _assert_consistent_links(ids, structure_id)
        count = query.filter(ParentContact.id.in_(ids)).delete(synchronize_session="fetch")
        db.session.commit()
        return count
    except Exception:
        db.session.rollback()
        raise

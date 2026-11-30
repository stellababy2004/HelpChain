"""Explicit, opt-in cleanup for soft-deleted parent contacts."""
from backend.extensions import db
from ..models import ParentContact, utc_now


def purge_expired_parent_contacts(now=None) -> int:
    """Purge only contacts explicitly soft-deleted and past their retention date."""
    cutoff = now or utc_now()
    rows = ParentContact.query.filter(ParentContact.deleted_at.isnot(None), ParentContact.retention_until.isnot(None), ParentContact.retention_until <= cutoff).all()
    for row in rows:
        db.session.delete(row)
    db.session.commit()
    return len(rows)

"""Retention boundary tests for parent records (disposable SQLite only)."""
from datetime import timedelta

from backend.models import Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.services.parent_retention import purge_expired_parent_contacts


def test_retention_purges_only_expired_soft_deleted_contacts(session):
    school = Structure(name="Retention school", slug="parent-retention-school")
    session.add(school)
    session.flush()
    now = utc_now()
    expired = ParentContact(structure_id=school.id, email="expired@test.local",
                            is_active=False, deleted_at=now - timedelta(days=35),
                            retention_until=now - timedelta(days=1))
    pending = ParentContact(structure_id=school.id, email="pending@test.local",
                            is_active=False, deleted_at=now - timedelta(days=1),
                            retention_until=now + timedelta(days=29))
    active = ParentContact(structure_id=school.id, email="active@test.local",
                           is_active=True, retention_until=now - timedelta(days=1))
    no_deadline = ParentContact(structure_id=school.id, email="no-deadline@test.local",
                                is_active=False, deleted_at=now - timedelta(days=40))
    session.add_all([expired, pending, active, no_deadline])
    session.commit()
    assert purge_expired_parent_contacts(now=now) == 1
    remaining = {row.email for row in ParentContact.query.filter_by(structure_id=school.id).all()}
    assert remaining == {"pending@test.local", "active@test.local", "no-deadline@test.local"}
    assert purge_expired_parent_contacts(now=now) == 0

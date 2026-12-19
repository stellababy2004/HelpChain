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
    assert purge_expired_parent_contacts(now=now, structure_id=school.id, dry_run=False) == 1
    remaining = {row.email for row in ParentContact.query.filter_by(structure_id=school.id).all()}
    assert remaining == {"pending@test.local", "active@test.local", "no-deadline@test.local"}
    assert purge_expired_parent_contacts(now=now, structure_id=school.id, dry_run=False) == 0

def test_retention_dry_run_and_tenant_scope(session):
    import pytest

    school = Structure(name="School A", slug="retention-a")
    other = Structure(name="School B", slug="retention-b")
    session.add_all([school, other])
    session.flush()
    now = utc_now()
    for tenant, email, active in [
        (school, "expired-a@test.local", False),
        (other, "expired-b@test.local", False),
        (school, "active-a@test.local", True),
    ]:
        session.add(ParentContact(
            structure_id=tenant.id, email=email, is_active=active,
            deleted_at=now - timedelta(days=40),
            retention_until=now - timedelta(days=1),
        ))
    session.commit()
    with pytest.raises(ValueError):
        purge_expired_parent_contacts(now=now, structure_id=0)
    assert purge_expired_parent_contacts(now=now, structure_id=school.id) == 1
    assert ParentContact.query.filter_by(structure_id=school.id).count() == 2
    assert purge_expired_parent_contacts(now=now, structure_id=school.id, dry_run=False) == 1
    assert ParentContact.query.filter_by(structure_id=other.id).count() == 1
    assert ParentContact.query.filter_by(structure_id=school.id).one().is_active



def test_retention_refuses_foreign_token(session):
    import pytest
    from backend.helpchain_backend.src.models.parent_communication import ParentAccessToken

    a = Structure(name="Retention A", slug="retention-invalid-a")
    b = Structure(name="Retention B", slug="retention-invalid-b")
    session.add_all([a, b])
    session.flush()
    now = utc_now()
    parent = ParentContact(
        structure_id=a.id, email="invalid@test.local", is_active=False,
        deleted_at=now-timedelta(days=40), retention_until=now,
    )
    session.add(parent)
    session.flush()
    pid, sid = parent.id, a.id
    session.add(ParentAccessToken(
        structure_id=b.id, parent_contact_id=pid, token_hash="a"*64,
        expires_at=now+timedelta(days=1),
    ))
    session.commit()
    with pytest.raises(ValueError, match="Inconsistent tenant links"):
        purge_expired_parent_contacts(now=now, structure_id=sid, dry_run=False)
    assert session.get(ParentContact, pid) is not None
    assert ParentAccessToken.query.filter_by(parent_contact_id=pid).count() == 1


import pytest

@pytest.mark.parametrize("kind", ["announcement", "event", "membership", "annotation"])
def test_retention_refuses_foreign_links(session, kind):
    from backend.models import AdminUser
    from backend.helpchain_backend.src.models.parent_communication import (
        SchoolAnnouncement, AnnouncementRecipient, SchoolEvent, EventRecipient,
    )
    from backend.helpchain_backend.src.models.school_class_membership import SchoolClassParentMembership
    from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
    from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher
    from backend.helpchain_backend.src.models.school_private_file import SchoolPrivateLessonFile
    from backend.helpchain_backend.src.models.school_lesson_annotation import SchoolLessonAnnotation
    a = Structure(name="A", slug="guard-a")
    b = Structure(name="B", slug="guard-b")
    session.add_all([a,b])
    session.flush()
    now = utc_now()
    p = ParentContact(structure_id=a.id, email="synthetic@test.local", is_active=False,
                      deleted_at=now-timedelta(days=40), retention_until=now)
    admin = AdminUser(structure_id=b.id, username="synthetic", email="admin@test.local", password_hash="x")
    c = SchoolClass(structure_id=b.id, name="Class")
    t = SchoolTeacher(structure_id=b.id, email="teacher@test.local", display_name="Test")
    session.add_all([p,admin,c,t])
    session.flush()
    pid,sid=p.id,a.id
    if kind == "announcement":
        n=SchoolAnnouncement(structure_id=b.id,created_by_admin_id=admin.id,title="Test",body="Test")
        session.add(n); session.flush()
        link=AnnouncementRecipient(announcement_id=n.id,parent_contact_id=pid)
    elif kind == "event":
        e=SchoolEvent(structure_id=b.id,created_by_admin_id=admin.id,title="Test",starts_at=now)
        session.add(e); session.flush()
        link=EventRecipient(event_id=e.id,parent_contact_id=pid)
    elif kind == "membership":
        link=SchoolClassParentMembership(structure_id=a.id,class_id=c.id,parent_contact_id=pid)
    else:
        l=SchoolLesson(structure_id=b.id,class_id=c.id,created_by_teacher_id=t.id,subject="Math",title="Test",lesson_date=now.date())
        session.add(l); session.flush()
        f=SchoolPrivateLessonFile(structure_id=b.id,lesson_id=l.id,uploaded_by_teacher_id=t.id,label="Test",object_key="synthetic",content_type="application/pdf",size_bytes=1)
        session.add(f); session.flush()
        link=SchoolLessonAnnotation(structure_id=a.id,lesson_file_id=f.id,parent_contact_id=pid)
    session.add(link); session.flush()
    link_type,link_id=type(link),link.id
    session.commit()
    with pytest.raises(ValueError,match="Inconsistent tenant links"):
        purge_expired_parent_contacts(now=now,structure_id=sid,dry_run=False)
    assert session.get(ParentContact,pid) is not None
    assert session.get(link_type,link_id) is not None

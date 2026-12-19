"""Opt-in regression for concurrent tenant reassignment on disposable PostgreSQL."""

import os
from datetime import timedelta

import pytest
from flask import Flask
from sqlalchemy.exc import OperationalError
from sqlalchemy.engine import make_url

from backend.extensions import db
from backend.models import Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import (
    ParentContact,
    ParentAccessToken,
)
from backend.helpchain_backend.src.services import parent_retention as svc


@pytest.mark.parametrize(
    "kind", ["token", "announcement", "event", "membership", "annotation"]
)
def test_retention_blocks_concurrent_reassignment(monkeypatch, kind):
    url = os.getenv("HC_ISOLATED_POSTGRES_TEST_URL")
    if not url:
        pytest.skip("isolated PostgreSQL URL not set")
    parsed = make_url(url)
    assert (parsed.host, parsed.port, parsed.database) == (
        "127.0.0.1",
        55439,
        "retention_test",
    )
    app = Flask(__name__)
    app.config.update(SQLALCHEMY_DATABASE_URI=url, TESTING=True)
    db.init_app(app)
    with app.app_context():
        from sqlalchemy import inspect

        assert not inspect(db.engine).get_table_names(), "Refuse nonempty database"
        try:
            db.create_all()
            a = Structure(name="A", slug="race-a")
            b = Structure(name="B", slug="race-b")
            db.session.add_all([a, b])
            db.session.flush()
            aid, bid = a.id, b.id
            now = utc_now()
            parent = ParentContact(
                structure_id=aid,
                email="synthetic@test.local",
                is_active=False,
                deleted_at=now - timedelta(days=40),
                retention_until=now,
            )
            db.session.add(parent)
            db.session.flush()
            from backend.models import AdminUser
            from backend.helpchain_backend.src.models.parent_communication import (
                SchoolAnnouncement,
                AnnouncementRecipient,
                SchoolEvent,
                EventRecipient,
            )
            from backend.helpchain_backend.src.models.school_class_membership import (
                SchoolClassParentMembership,
            )
            from backend.helpchain_backend.src.models.school_lessons import (
                SchoolClass,
                SchoolLesson,
            )
            from backend.helpchain_backend.src.models.school_teacher import (
                SchoolTeacher,
            )
            from backend.helpchain_backend.src.models.school_private_file import (
                SchoolPrivateLessonFile,
            )
            from backend.helpchain_backend.src.models.school_lesson_annotation import (
                SchoolLessonAnnotation,
            )

            admin = AdminUser(
                structure_id=aid,
                username="synthetic",
                email="admin@test.local",
                password_hash="x",
            )
            c = SchoolClass(structure_id=aid, name="Class")
            t = SchoolTeacher(
                structure_id=aid, email="teacher@test.local", display_name="Test"
            )
            db.session.add_all([admin, c, t])
            db.session.flush()
            if kind == "token":
                link = ParentAccessToken(
                    structure_id=aid,
                    parent_contact_id=parent.id,
                    token_hash="a" * 64,
                    expires_at=now + timedelta(days=1),
                )
                owner = link
            elif kind == "announcement":
                owner = SchoolAnnouncement(
                    structure_id=aid,
                    created_by_admin_id=admin.id,
                    title="Test",
                    body="Test",
                )
                db.session.add(owner)
                db.session.flush()
                link = AnnouncementRecipient(
                    announcement_id=owner.id, parent_contact_id=parent.id
                )
            elif kind == "event":
                owner = SchoolEvent(
                    structure_id=aid,
                    created_by_admin_id=admin.id,
                    title="Test",
                    starts_at=now,
                )
                db.session.add(owner)
                db.session.flush()
                link = EventRecipient(event_id=owner.id, parent_contact_id=parent.id)
            elif kind == "membership":
                owner = c
                link = SchoolClassParentMembership(
                    structure_id=aid, class_id=c.id, parent_contact_id=parent.id
                )
            else:
                lesson = SchoolLesson(
                    structure_id=aid,
                    class_id=c.id,
                    created_by_teacher_id=t.id,
                    subject="Math",
                    title="Test",
                    lesson_date=now.date(),
                )
                db.session.add(lesson)
                db.session.flush()
                owner = SchoolPrivateLessonFile(
                    structure_id=aid,
                    lesson_id=lesson.id,
                    uploaded_by_teacher_id=t.id,
                    label="Test",
                    object_key="synthetic",
                    content_type="application/pdf",
                    size_bytes=1,
                )
                db.session.add(owner)
                db.session.flush()
                link = SchoolLessonAnnotation(
                    structure_id=aid,
                    lesson_file_id=owner.id,
                    parent_contact_id=parent.id,
                )
            db.session.add(link)
            db.session.flush()
            link_type, tid = type(link), link.id
            targets = [(owner.__tablename__, owner.id)]
            if kind in ("membership", "annotation"):
                targets.append((link.__tablename__, link.id))
            db.session.commit()
            original = svc._assert_consistent_links
            blocked = []

            def race(ids, sid):
                original(ids, sid)
                for table, ident in targets:
                    with pytest.raises(OperationalError) as exc:
                        with db.engine.begin() as conn:
                            conn.execute(db.text("SET LOCAL lock_timeout = '2s'"))
                            conn.execute(
                                db.text(
                                    f"UPDATE {table} SET structure_id=:sid WHERE id=:tid"
                                ),
                                {"sid": bid, "tid": ident},
                            )
                    assert exc.value.orig.pgcode == "55P03"
                    blocked.append(table)

            monkeypatch.setattr(svc, "_assert_consistent_links", race)
            assert (
                svc.purge_expired_parent_contacts(
                    now=now, structure_id=aid, dry_run=False
                )
                == 1
            )
            assert blocked == [table for table, _ in targets]
            assert db.session.get(link_type, tid) is None
            assert db.session.get(Structure, bid) is not None
        finally:
            db.session.rollback()
            db.session.remove()
            db.drop_all()

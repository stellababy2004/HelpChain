"""Authorization regressions for private school lesson files (all data is synthetic)."""

from datetime import UTC, date, datetime
from io import BytesIO

from backend.models import Structure
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.models.school_class_membership import (
    SchoolClassParentMembership,
)
from backend.helpchain_backend.src.models.school_lessons import (
    SchoolClass,
    SchoolLesson,
)
from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.models.school_teacher import (
    SchoolTeacher,
    SchoolTeacherClassGrant,
)
from backend.helpchain_backend.src.services import school_object_storage as storage


def _seed(session):
    one = Structure(name="Synthetic school one", slug="synthetic-private-files-one")
    two = Structure(name="Synthetic school two", slug="synthetic-private-files-two")
    session.add_all([one, two])
    session.flush()
    teacher = SchoolTeacher(
        structure_id=one.id,
        email="teacher@test.invalid",
        display_name="Teacher",
        is_active=True,
    )
    other_teacher = SchoolTeacher(
        structure_id=one.id,
        email="other-teacher@test.invalid",
        display_name="Other",
        is_active=True,
    )
    parent = ParentContact(structure_id=one.id, email="parent@test.invalid")
    outsider = ParentContact(structure_id=two.id, email="outsider@test.invalid")
    klass = SchoolClass(structure_id=one.id, name="A")
    other_class = SchoolClass(structure_id=one.id, name="B")
    foreign_class = SchoolClass(structure_id=two.id, name="A")
    session.add_all(
        [teacher, other_teacher, parent, outsider, klass, other_class, foreign_class]
    )
    session.flush()
    session.add(
        SchoolTeacherClassGrant(
            structure_id=one.id, teacher_id=teacher.id, class_id=klass.id
        )
    )
    session.add(
        SchoolClassParentMembership(
            structure_id=one.id, class_id=klass.id, parent_contact_id=parent.id
        )
    )
    lesson = SchoolLesson(
        structure_id=one.id,
        class_id=klass.id,
        created_by_teacher_id=teacher.id,
        created_by_admin_id=None,
        subject="Math",
        title="Published",
        lesson_date=date(2026, 12, 3),
        published_at=datetime.now(UTC),
    )
    draft = SchoolLesson(
        structure_id=one.id,
        class_id=klass.id,
        created_by_teacher_id=teacher.id,
        created_by_admin_id=None,
        subject="Math",
        title="Draft",
        lesson_date=date(2026, 12, 3),
    )
    session.add_all([lesson, draft])
    session.commit()
    return (
        one,
        two,
        teacher,
        other_teacher,
        parent,
        outsider,
        klass,
        other_class,
        lesson,
        draft,
    )


def _teacher_session(client, teacher):
    with client.session_transaction() as state:
        state.update(
            {
                "school_teacher_id": teacher.id,
                "school_teacher_structure_id": teacher.structure_id,
            }
        )


def _parent_session(client, parent):
    with client.session_transaction() as state:
        state.update(
            {"parent_contact_id": parent.id, "parent_structure_id": parent.structure_id}
        )


def test_authorized_teacher_can_upload_and_unauthorized_teacher_cannot(
    app, client, session, monkeypatch
):
    _, _, teacher, other_teacher, _, _, klass, other_class, lesson, _ = _seed(session)
    key = storage.private_object_key(
        structure_id=teacher.structure_id,
        lesson_id=lesson.id,
        content_type="application/pdf",
    )
    monkeypatch.setattr(
        "backend.helpchain_backend.src.routes.school_teacher_portal.upload_private",
        lambda **_: (key, "application/pdf"),
    )
    monkeypatch.setattr(
        "backend.helpchain_backend.src.routes.school_teacher_portal.signed_download_url",
        lambda **_: "https://r2.example.invalid/signed",
    )
    _teacher_session(client, teacher)
    path = f"/teachers/classes/{klass.id}/lessons/{lesson.id}/files"
    response = client.post(
        path,
        data={"label": "Lesson", "file": (BytesIO(b"%PDF-1.7 test"), "lesson.pdf")},
    )
    assert response.status_code == 303
    item = SchoolPrivateLessonFile.query.filter_by(lesson_id=lesson.id).one()
    assert (
        client.get(f"/teachers/classes/{klass.id}/files/{item.id}").status_code == 303
    )
    session.delete(
        SchoolTeacherClassGrant.query.filter_by(
            teacher_id=teacher.id, class_id=klass.id
        ).one()
    )
    session.commit()
    assert (
        client.get(f"/teachers/classes/{klass.id}/files/{item.id}").status_code == 404
    )
    _teacher_session(client, other_teacher)
    denied = client.post(
        f"/teachers/classes/{klass.id}/lessons/{lesson.id}/files",
        data={"label": "x", "file": (BytesIO(b"%PDF-"), "x.pdf")},
    )
    assert denied.status_code == 404


def test_parent_download_requires_published_current_membership_and_tenant(
    app, client, session, monkeypatch
):
    one, _, teacher, _, parent, outsider, klass, _, lesson, draft = _seed(session)
    published_key = storage.private_object_key(
        structure_id=one.id, lesson_id=lesson.id, content_type="application/pdf"
    )
    draft_key = storage.private_object_key(
        structure_id=one.id, lesson_id=draft.id, content_type="application/pdf"
    )
    published = SchoolPrivateLessonFile(
        structure_id=one.id,
        lesson_id=lesson.id,
        uploaded_by_teacher_id=teacher.id,
        label="PDF",
        object_key=published_key,
        content_type="application/pdf",
        size_bytes=10,
    )
    hidden = SchoolPrivateLessonFile(
        structure_id=one.id,
        lesson_id=draft.id,
        uploaded_by_teacher_id=teacher.id,
        label="Draft",
        object_key=draft_key,
        content_type="application/pdf",
        size_bytes=10,
    )
    session.add_all([published, hidden])
    session.commit()
    monkeypatch.setattr(
        storage, "signed_download_url", lambda **_: "https://r2.example.invalid/signed"
    )
    _parent_session(client, parent)
    assert client.get(f"/parents/lessons/files/{published.id}").status_code == 303
    assert client.get(f"/parents/lessons/files/{hidden.id}").status_code == 404
    session.delete(
        SchoolClassParentMembership.query.filter_by(
            class_id=klass.id, parent_contact_id=parent.id
        ).one()
    )
    session.commit()
    assert client.get(f"/parents/lessons/files/{published.id}").status_code == 404
    _parent_session(client, outsider)
    assert client.get(f"/parents/lessons/files/{published.id}").status_code == 404


def test_r2_failure_leaves_no_metadata_record(app, client, session, monkeypatch):
    _, _, teacher, _, _, _, klass, _, lesson, _ = _seed(session)
    monkeypatch.setattr(
        "backend.helpchain_backend.src.routes.school_teacher_portal.upload_private",
        lambda **_: (_ for _ in ()).throw(storage.SchoolStorageUnavailable()),
    )
    _teacher_session(client, teacher)
    response = client.post(
        f"/teachers/classes/{klass.id}/lessons/{lesson.id}/files",
        data={"label": "PDF", "file": (BytesIO(b"%PDF-"), "lesson.pdf")},
    )
    assert response.status_code == 503
    assert SchoolPrivateLessonFile.query.filter_by(lesson_id=lesson.id).count() == 0

"""Synthetic authorization regressions for the school PDF reader."""

from tests.test_school_private_lesson_files_security import _seed, _parent_session
from backend.helpchain_backend.src.models.school_class_membership import (
    SchoolClassParentMembership,
)
from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.services import school_object_storage as storage


def test_pdf_reader_requires_live_membership_and_published_lesson(
    app, client, session, monkeypatch
):
    one, _, teacher, _, parent, outsider, klass, _, lesson, draft = _seed(session)

    def make_file(item_lesson):
        item = SchoolPrivateLessonFile(
            structure_id=one.id,
            lesson_id=item_lesson.id,
            uploaded_by_teacher_id=teacher.id,
            label="PDF",
            object_key=storage.private_object_key(
                structure_id=one.id,
                lesson_id=item_lesson.id,
                content_type="application/pdf",
            ),
            content_type="application/pdf",
            size_bytes=12,
        )
        session.add(item)
        session.flush()
        return item

    published = make_file(lesson)
    hidden = make_file(draft)
    session.commit()
    monkeypatch.setattr(storage, "read_private_pdf", lambda **_: b"%PDF-1.7 test")
    _parent_session(client, parent)
    viewer = f"/parents/lessons/files/{published.id}/read"
    inline = f"/parents/lessons/files/{published.id}/inline-pdf"
    assert client.get(viewer).status_code == 200
    response = client.get(inline)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "private, no-store"
    assert response.headers["Content-Type"].startswith("application/pdf")
    for suffix in ("read", "inline-pdf"):
        assert (
            client.get(f"/parents/lessons/files/{hidden.id}/{suffix}").status_code
            == 404
        )
    annotations = f"/parents/lessons/files/{published.id}/annotations"
    assert client.get(annotations).json == {"version": 1, "strokes": {}}
    sample = {
        "version": 1,
        "strokes": {
            "1": [
                {"tool": "pen", "color": "#2061b6", "page": 1, "points": [[0.2, 0.3]]}
            ]
        },
    }
    assert client.put(annotations, json=sample).status_code == 200
    assert client.get(annotations).json == sample
    assert (
        client.put(
            annotations,
            json={
                "version": 1,
                "strokes": {
                    "1": [
                        {
                            "tool": "pen",
                            "color": "#2061b6",
                            "page": 1,
                            "points": [[9, 0]],
                        }
                    ]
                },
            },
        ).status_code
        == 400
    )
    assert (
        client.get(f"/parents/lessons/files/{hidden.id}/annotations").status_code == 404
    )
    session.delete(
        SchoolClassParentMembership.query.filter_by(
            class_id=klass.id, parent_contact_id=parent.id
        ).one()
    )
    session.commit()
    assert client.get(viewer).status_code == 404
    assert client.get(inline).status_code == 404
    assert client.get(annotations).status_code == 404
    assert client.put(annotations, json=sample).status_code == 404
    _parent_session(client, outsider)
    assert client.get(viewer).status_code == 404
    assert client.get(inline).status_code == 404
    assert client.get(annotations).status_code == 404

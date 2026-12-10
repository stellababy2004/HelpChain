"""Teacher-only PDF annotations, grant revocation and tenant isolation."""

from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacherClassGrant
from backend.helpchain_backend.src.services import school_object_storage as storage
from tests.test_school_private_lesson_files_security import _seed, _teacher_session


def test_teacher_reader_authorization_and_annotations(
    app, client, session, monkeypatch
):
    one, _, teacher, other_teacher, _, _, klass, _, lesson, _ = _seed(session)
    item = SchoolPrivateLessonFile(
        structure_id=one.id,
        lesson_id=lesson.id,
        uploaded_by_teacher_id=teacher.id,
        label="PDF",
        object_key=storage.private_object_key(
            structure_id=one.id, lesson_id=lesson.id, content_type="application/pdf"
        ),
        content_type="application/pdf",
        size_bytes=12,
    )
    session.add(item)
    session.commit()
    monkeypatch.setattr(storage, "read_private_pdf", lambda **_: b"%PDF-1.4 test")
    base = f"/teachers/classes/{klass.id}/files/{item.id}"
    _teacher_session(client, teacher)
    assert client.get(base + "/read").status_code == 200
    assert client.get(base + "/inline-pdf").status_code == 200
    assert client.get(base + "/annotations").json == {"version": 1, "strokes": {}}
    payload = {
        "version": 1,
        "strokes": {
            "1": [
                {"tool": "pen", "color": "#2061b6", "page": 1, "points": [[0.1, 0.2]]}
            ]
        },
    }
    assert client.put(base + "/annotations", json=payload).status_code == 200
    assert client.get(base + "/annotations").json == payload
    assert (
        client.put(
            base + "/annotations",
            json={
                "version": 1,
                "strokes": {
                    "1": [
                        {
                            "tool": "pen",
                            "color": "#2061b6",
                            "page": 1,
                            "points": [[2, 0]],
                        }
                    ]
                },
            },
        ).status_code
        == 400
    )
    _teacher_session(client, other_teacher)
    assert client.get(base + "/read").status_code == 404
    assert client.get(base + "/annotations").status_code == 404
    assert client.put(base + "/annotations", json=payload).status_code == 404
    _teacher_session(client, teacher)
    grant = SchoolTeacherClassGrant.query.filter_by(
        teacher_id=teacher.id, class_id=klass.id
    ).one()
    session.delete(grant)
    session.commit()
    assert client.get(base + "/read").status_code == 404
    assert client.get(base + "/inline-pdf").status_code == 404
    assert client.get(base + "/annotations").status_code == 404
    assert client.put(base + "/annotations", json=payload).status_code == 404

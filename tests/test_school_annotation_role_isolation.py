"""Ensure parent and teacher annotations never leak across roles or tenants."""

from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.services import school_object_storage as storage
from tests.test_school_private_lesson_files_security import (
    _parent_session,
    _seed,
    _teacher_session,
)


def test_parent_teacher_annotation_isolation_and_revocation(app, client, session):
    one, _, teacher, other_teacher, parent, outsider, klass, _, lesson, _ = _seed(
        session
    )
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
    parent_url = f"/parents/lessons/files/{item.id}/annotations"
    teacher_url = f"/teachers/classes/{klass.id}/files/{item.id}/annotations"
    parent_data = {
        "version": 1,
        "strokes": {
            "1": [
                {"tool": "pen", "color": "#2061b6", "page": 1, "points": [[0.1, 0.2]]}
            ]
        },
    }
    teacher_data = {
        "version": 1,
        "strokes": {
            "2": [
                {
                    "tool": "marker",
                    "color": "#ff0000",
                    "page": 2,
                    "points": [[0.7, 0.8]],
                }
            ]
        },
    }

    with client.session_transaction() as state:
        state.clear()
    _parent_session(client, parent)
    assert client.put(parent_url, json=parent_data).status_code == 200
    assert client.get(parent_url).json == parent_data
    assert client.get(teacher_url).status_code in (303, 401, 403)

    with client.session_transaction() as state:
        state.clear()
    _teacher_session(client, teacher)
    assert client.get(teacher_url).json == {"version": 1, "strokes": {}}
    assert client.put(teacher_url, json=teacher_data).status_code == 200
    assert client.get(teacher_url).json == teacher_data
    assert client.get(parent_url).status_code in (303, 401, 403)

    with client.session_transaction() as state:
        state.clear()
    _parent_session(client, parent)
    assert client.get(parent_url).json == parent_data
    _parent_session(client, outsider)
    assert client.get(parent_url).status_code == 404
    assert client.put(parent_url, json=parent_data).status_code == 404

    with client.session_transaction() as state:
        state.clear()
    _teacher_session(client, other_teacher)
    assert client.get(teacher_url).status_code == 404
    assert client.put(teacher_url, json=teacher_data).status_code == 404

    with client.session_transaction() as state:
        state.clear()
    _teacher_session(client, teacher)
    assert client.get(teacher_url).json == teacher_data

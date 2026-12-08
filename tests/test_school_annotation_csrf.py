"""Real CSRF gate for parent annotation writes."""

import re

from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.services import school_object_storage as storage
from tests.test_school_private_lesson_files_security import _parent_session, _seed


def test_annotation_put_rejects_missing_and_invalid_csrf(app, client, session):
    one, _, teacher, _, parent, _, _, _, lesson, _ = _seed(session)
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
    _parent_session(client, parent)
    url = f"/parents/lessons/files/{item.id}/annotations"
    viewer = f"/parents/lessons/files/{item.id}/read"
    payload = {"version": 1, "strokes": {}}
    app.config["WTF_CSRF_ENABLED"] = True
    try:
        assert client.put(url, json=payload).status_code == 400
        assert (
            client.put(
                url, json=payload, headers={"X-CSRFToken": "invalid"}
            ).status_code
            == 400
        )
        response = client.get(viewer)
        assert response.status_code == 200
        match = re.search(rb'data-csrf="([^"]+)"', response.data)
        assert match and match.group(1)
        assert (
            client.put(
                url, json=payload, headers={"X-CSRFToken": match.group(1).decode()}
            ).status_code
            == 200
        )
    finally:
        app.config["WTF_CSRF_ENABLED"] = False

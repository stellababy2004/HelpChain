"""Full teacher -> parent lesson workflow; isolated synthetic data and fake object storage."""
from io import BytesIO
from runpy import run_path
from pathlib import Path
from backend.helpchain_backend.src.models.school_lessons import SchoolLesson
from backend.helpchain_backend.src.models.school_private_file import SchoolPrivateLessonFile
from backend.helpchain_backend.src.services import school_object_storage as storage

_helpers = run_path(str(Path(__file__).with_name("test_school_private_lesson_files_security.py")))
_seed, _teacher_session, _parent_session = (_helpers[k] for k in ("_seed", "_teacher_session", "_parent_session"))

def test_teacher_creates_homework_pdf_publishes_only_own_class_parent_sees(app, client, session, monkeypatch):
    one, _, teacher, _, parent, outsider, klass, other_class, _, _ = _seed(session)
    objects = {}
    class FakeS3:
        def put_object(self, **kw):
            objects[kw["Key"]] = kw["Body"]
        def generate_presigned_url(self, action, Params, ExpiresIn):
            assert Params["Key"] in objects and ExpiresIn <= 300
            return "https://storage.example.invalid/synthetic-pdf"
    monkeypatch.setattr(storage, "_storage_client", lambda: (FakeS3(), "synthetic-bucket"))
    _teacher_session(client, teacher)
    create = client.post(f"/teachers/classes/{klass.id}/lessons/create", data={
        "title": "Synthetic alphabet lesson", "subject": "Bulgarian",
        "lesson_date": "2026-12-04", "summary": "Letter A", "homework": "Write five A words"})
    assert create.status_code == 303
    lesson = SchoolLesson.query.filter_by(title="Synthetic alphabet lesson", class_id=klass.id).one()
    assert lesson.published_at is None and lesson.homework == "Write five A words"
    _parent_session(client, parent)
    before = client.get("/parents/lessons?lang=bg")
    assert before.status_code == 200 and b"Synthetic alphabet lesson" not in before.data
    _teacher_session(client, teacher)
    pdf_bytes = b"%PDF-1.4\n% synthetic PDF payload\n%%EOF"
    upload = client.post(f"/teachers/classes/{klass.id}/lessons/{lesson.id}/files", data={
        "label": "Synthetic lesson PDF", "file": (BytesIO(pdf_bytes), "lesson.pdf")})
    assert upload.status_code == 303
    item = SchoolPrivateLessonFile.query.filter_by(lesson_id=lesson.id).one()
    assert objects[item.object_key] == pdf_bytes
    publish = client.post(f"/teachers/classes/{klass.id}/lessons/{lesson.id}/publish")
    assert publish.status_code == 303
    session.refresh(lesson)
    assert lesson.published_at is not None
    _parent_session(client, parent)
    after = client.get("/parents/lessons?lang=bg")
    assert after.status_code == 200 and b"Synthetic alphabet lesson" in after.data
    assert b"Write five A words" in after.data
    access = client.get(f"/parents/lessons/files/{item.id}")
    assert access.status_code == 303 and access.headers["Location"].startswith("https://storage.example.invalid/")
    _parent_session(client, outsider)
    assert b"Synthetic alphabet lesson" not in client.get("/parents/lessons?lang=bg").data
    assert client.get(f"/parents/lessons/files/{item.id}").status_code == 404

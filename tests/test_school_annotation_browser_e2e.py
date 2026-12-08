"""Local-only Edge E2E: PDF drawing, persistence and reload, real CSRF."""

import io
import os
import threading

from playwright.sync_api import expect, sync_playwright
from reportlab.pdfgen import canvas
from werkzeug.serving import make_server

from backend.helpchain_backend.src.models.school_private_file import (
    SchoolPrivateLessonFile,
)
from backend.helpchain_backend.src.services import school_object_storage as storage
from tests.test_school_private_lesson_files_security import _parent_session, _seed


def test_browser_draw_save_reload(app, client, session, monkeypatch):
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
        size_bytes=200,
    )
    session.add(item)
    session.commit()
    buffer = io.BytesIO()
    doc = canvas.Canvas(buffer, pagesize=(300, 400))
    doc.drawString(40, 350, "School PDF test")
    doc.showPage()
    doc.drawString(40, 350, "Page two")
    doc.save()
    monkeypatch.setattr(storage, "read_private_pdf", lambda **_: buffer.getvalue())
    _parent_session(client, parent)
    app.config["WTF_CSRF_ENABLED"] = True
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        # Chromium on Linux requires a short Unix socket path for its profile.
        # The CI runner TMPDIR is nested too deeply for Edge ProcessSingleton.
        if os.name == "posix":
            monkeypatch.setenv("TMPDIR", "/tmp")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:
                context = browser.new_context()
                cookie = client.get_cookie("session")
                assert cookie is not None
                context.add_cookies(
                    [
                        {
                            "name": "session",
                            "value": cookie.value,
                            "url": base,
                            "httpOnly": True,
                        }
                    ]
                )
                page = context.new_page()
                page.goto(f"{base}/parents/lessons/files/{item.id}/read")
                expect(page.locator("#counter")).to_contain_text("2", timeout=25000)
                page.locator(".ink").first.click(position={"x": 80, "y": 90})
                page.locator("#save").click()
                page.get_by_text("Рисунките са запазени успешно.").wait_for(
                    timeout=10000
                )
                page.reload()
                expect(page.locator("#counter")).to_contain_text("2", timeout=25000)
                assert page.locator(".ink").first.is_visible()
                result = client.get(f"/parents/lessons/files/{item.id}/annotations")
                assert result.status_code == 200
                assert len(result.json["strokes"]["1"]) == 1
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        app.config["WTF_CSRF_ENABLED"] = False

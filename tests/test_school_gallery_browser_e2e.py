"""Local browser gallery flow with synthetic images and real CSRF."""

import io
import os
import threading
from PIL import Image
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server
from backend.helpchain_backend.src.services import school_gallery_storage as storage
from tests.test_school_private_lesson_files_security import (
    _seed,
    _teacher_session,
    _parent_session,
)


def test_gallery_browser(app, session, monkeypatch):
    _, _, teacher, _, parent, outsider, klass, _, _, _ = _seed(session)
    clients = [app.test_client() for _ in range(3)]
    _teacher_session(clients[0], teacher)
    _parent_session(clients[1], parent)
    _parent_session(clients[2], outsider)
    cookies = [c.get_cookie("session").value for c in clients]
    image = io.BytesIO()
    Image.new("RGB", (32, 32), "green").save(image, format="PNG")
    payload = image.getvalue()

    class FakeStorage:
        def put_object(self, **kwargs):
            self.body = kwargs["Body"]

        def generate_presigned_url(self, *args, **kwargs):
            return "https://gallery.test.invalid/photo.png"

    monkeypatch.setenv("SCHOOL_OBJECT_ENDPOINT", "https://gallery.test.invalid")
    fake = FakeStorage()
    monkeypatch.setattr(storage, "_storage_client", lambda: (fake, "synthetic"))
    app.config["WTF_CSRF_ENABLED"] = True
    server = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        # Keep the Linux Edge Unix socket path below the OS limit.
        if os.name == "posix":
            monkeypatch.setenv("TMPDIR", "/tmp")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            try:

                def serve_local(route):
                    if "/gallery/photos/" in route.request.url:
                        response = route.fetch(max_redirects=0)
                        if response.status == 303:
                            assert (
                                response.headers["location"]
                                == "https://gallery.test.invalid/photo.png"
                            )
                            route.fulfill(
                                status=200, content_type="image/png", body=fake.body
                            )
                        else:
                            route.fulfill(response=response)
                    else:
                        route.continue_()

                pages = []
                for cookie in cookies:
                    ctx = browser.new_context()
                    ctx.route(
                        "**/*",
                        lambda route: (
                            serve_local(route)
                            if route.request.url.startswith(base + "/")
                            else (
                                route.fulfill(
                                    status=200, content_type="image/png", body=payload
                                )
                                if route.request.url
                                == "https://gallery.test.invalid/photo.png"
                                else route.abort()
                            )
                        ),
                    )
                    ctx.add_cookies([{"name": "session", "value": cookie, "url": base}])
                    pages.append(ctx.new_page())
                t, p, o = pages
                t.goto(base + "/teachers/gallery?lang=fr")
                t.locator("#title").fill("Browser album")
                t.locator("#class_id").select_option(str(klass.id))
                t.locator("form").first.locator("button").click()
                expect(t.get_by_role("heading", name="Browser album")).to_be_visible()
                t.locator("input[name=label]").fill("Synthetic photo")
                t.locator("input[type=file]").set_input_files(
                    {"name": "test.png", "mimeType": "image/png", "buffer": payload}
                )
                t.locator("input[name=permission_confirmed]").check()
                t.locator("form[enctype]").locator("button").click()
                expect(t.locator("img[alt='Synthetic photo']")).to_be_visible()
                p.goto(base + "/parents/gallery")
                expect(p.get_by_text("Browser album")).to_have_count(0)
                t.locator("form[action*='/publish']").locator("button").click()
                p.reload()
                expect(p.get_by_role("heading", name="Browser album")).to_be_visible()
                img = p.locator("img[alt='Synthetic photo']")
                expect(img).to_be_visible()
                img.evaluate("(img) => img.decode()")
                path = img.get_attribute("src")
                o.goto(base + "/parents/gallery")
                expect(o.get_by_text("Browser album")).to_have_count(0)
                assert o.request.get(base + path).status == 404
                assert p.locator("input[type=file]").count() == 0
            finally:
                browser.close()
    finally:
        server.shutdown()
        thread.join(timeout=5)
        app.config["WTF_CSRF_ENABLED"] = False

from backend.helpchain_backend.src.models.school_gallery import (
    SchoolGalleryAlbum,
    SchoolGalleryPhoto,
)
from backend.helpchain_backend.src.services import (
    school_gallery_storage,
    school_gallery_deletion,
)
from tests.test_school_private_lesson_files_security import (
    _seed,
    _teacher_session,
    _parent_session,
)


def test_gallery_access_and_retry(client, session, monkeypatch):
    one, _, teacher, other, parent, outsider, klass, other_class, _, _ = _seed(session)
    _teacher_session(client, teacher)
    assert (
        client.post(
            "/teachers/gallery/albums",
            data={"title": "Forbidden", "class_id": other_class.id},
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/teachers/gallery/albums",
            data={"title": "Synthetic album", "class_id": klass.id},
        ).status_code
        == 303
    )
    album = SchoolGalleryAlbum.query.filter_by(structure_id=one.id).one()
    photo = SchoolGalleryPhoto(
        structure_id=one.id,
        album_id=album.id,
        label="Synthetic photo",
        object_key=f"schools/{one.id}/gallery/{album.id}/" + "a" * 48 + ".jpg",
        content_type="image/jpeg",
        size_bytes=10,
    )
    session.add(photo)
    session.commit()
    pid = photo.id
    monkeypatch.setattr(
        school_gallery_storage,
        "photo_url",
        lambda *a: "https://r2.example.invalid/signed",
    )
    _parent_session(client, parent)
    assert client.get(f"/parents/gallery/photos/{pid}").status_code == 404
    _teacher_session(client, other)
    assert (
        client.post(f"/teachers/gallery/albums/{album.id}/publish").status_code == 404
    )
    _teacher_session(client, teacher)
    assert client.get("/teachers/gallery").status_code == 200
    assert (
        client.post(f"/teachers/gallery/albums/{album.id}/publish").status_code == 303
    )
    _parent_session(client, parent)
    assert client.get("/parents/gallery").status_code == 200
    assert client.get(f"/parents/gallery/photos/{pid}").status_code == 303
    _parent_session(client, outsider)
    assert client.get(f"/parents/gallery/photos/{pid}").status_code == 404

    def fail(*args):
        raise RuntimeError("synthetic storage failure")

    monkeypatch.setattr(school_gallery_deletion, "delete_photo_object", fail)
    _teacher_session(client, teacher)
    assert client.post(f"/teachers/gallery/photos/{pid}/delete").status_code == 503
    _parent_session(client, parent)
    assert client.get(f"/parents/gallery/photos/{pid}").status_code == 404
    monkeypatch.setattr(school_gallery_deletion, "delete_photo_object", lambda *a: None)
    _teacher_session(client, teacher)
    assert client.post(f"/teachers/gallery/photos/{pid}/delete").status_code == 303
    assert client.post(f"/teachers/gallery/albums/{album.id}/delete").status_code == 303


def test_gallery_upload_validation(client, session, monkeypatch):
    from io import BytesIO
    from PIL import Image

    one, _, teacher, other, parent, _, klass, _, _, _ = _seed(session)
    _teacher_session(client, teacher)
    assert (
        client.post(
            "/teachers/gallery/albums", data={"title": "Upload", "class_id": klass.id}
        ).status_code
        == 303
    )
    album = SchoolGalleryAlbum.query.filter_by(structure_id=one.id).one()
    path = f"/teachers/gallery/albums/{album.id}/photos"

    class FakeStorage:
        def put_object(self, **kwargs):
            self.saved = kwargs

    fake = FakeStorage()
    monkeypatch.setattr(
        school_gallery_storage, "_storage_client", lambda: (fake, "synthetic")
    )

    def form(permission="yes", valid=True):
        data = BytesIO()
        Image.new("RGB", (32, 32)).save(data, format="PNG")
        return {
            "label": "Synthetic",
            "permission_confirmed": permission,
            "photo": (BytesIO(data.getvalue() if valid else b"invalid"), "photo.png"),
        }

    assert client.post(path, data=form("no")).status_code == 400
    assert client.post(path, data=form(valid=False)).status_code == 400
    _teacher_session(client, other)
    assert client.post(path, data=form()).status_code == 404
    _teacher_session(client, teacher)
    assert client.post(path, data=form()).status_code == 303
    photo = SchoolGalleryPhoto.query.filter_by(album_id=album.id).one()
    assert photo.size_bytes == len(fake.saved["Body"])
    assert fake.saved["CacheControl"] == "private, no-store"
    assert (
        client.post(f"/teachers/gallery/albums/{album.id}/publish").status_code == 303
    )
    assert client.post(path, data=form()).status_code == 409


def test_admin_gallery_scope(app, client, session, monkeypatch):
    from backend.models import AdminUser
    from tests.test_school_admin_lesson_delete import _login

    one, two, teacher, _, parent, outsider, klass, _, _, _ = _seed(session)
    admins = [
        AdminUser(
            username=f"gallery-admin-{s.id}",
            email=f"gallery-{s.id}@test.invalid",
            password_hash="x",
            role="admin",
            structure_id=s.id,
            is_active=True,
        )
        for s in (one, two)
    ]
    session.add_all(admins)
    session.commit()
    base = "/admin/parent-communications/gallery"
    from flask import g

    g.pop("_current_admin_actor", None)
    g.pop("_session_admin_actor", None)
    g.pop("_login_user", None)
    client = app.test_client()
    _login(client, admins[0])
    assert (
        client.post(
            base + "/albums", data={"title": "Whole school", "class_id": "all"}
        ).status_code
        == 303
    )
    album = SchoolGalleryAlbum.query.filter_by(structure_id=one.id).one()
    assert album.class_id is None
    aid = album.id
    assert client.get(base).status_code == 200
    from flask import g

    g.pop("_current_admin_actor", None)
    g.pop("_session_admin_actor", None)
    g.pop("_login_user", None)
    client = app.test_client()
    _login(client, admins[1])
    assert "Whole school" not in client.get(base).get_data(as_text=True)
    assert client.post(f"{base}/albums/{aid}/delete").status_code == 404
    assert client.post(f"{base}/albums/{aid}/publish").status_code == 404
    from flask import g

    g.pop("_current_admin_actor", None)
    g.pop("_session_admin_actor", None)
    g.pop("_login_user", None)
    client = app.test_client()
    _login(client, admins[0])
    assert client.post(f"{base}/albums/{aid}/delete").status_code == 303


def test_gallery_failed_upload_recovery(client, session, monkeypatch):
    from io import BytesIO
    from PIL import Image

    one, _, teacher, _, parent, _, klass, _, _, _ = _seed(session)
    _teacher_session(client, teacher)
    assert (
        client.post(
            "/teachers/gallery/albums", data={"title": "Recovery", "class_id": klass.id}
        ).status_code
        == 303
    )
    album = SchoolGalleryAlbum.query.filter_by(structure_id=one.id).one()
    aid = album.id

    class FakeStorage:
        def put_object(self, **kwargs):
            raise RuntimeError("synthetic ambiguous upload")

    monkeypatch.setattr(
        school_gallery_storage, "_storage_client", lambda: (FakeStorage(), "synthetic")
    )
    data = BytesIO()
    Image.new("RGB", (32, 32)).save(data, format="PNG")
    data.seek(0)
    assert (
        client.post(
            f"/teachers/gallery/albums/{aid}/photos",
            data={
                "label": "Failed",
                "permission_confirmed": "yes",
                "photo": (data, "photo.png"),
            },
        ).status_code
        == 503
    )
    photo = SchoolGalleryPhoto.query.filter_by(album_id=aid).one()
    pid = photo.id
    assert photo.upload_pending
    assert client.get(f"/teachers/gallery/photos/{pid}").status_code == 404
    _parent_session(client, parent)
    assert client.get(f"/parents/gallery/photos/{pid}").status_code == 404
    _teacher_session(client, teacher)
    deleted = []
    monkeypatch.setattr(
        school_gallery_deletion,
        "delete_photo_object",
        lambda *args: deleted.append(args),
    )
    assert client.post(f"/teachers/gallery/photos/{pid}/delete").status_code == 303
    assert len(deleted) == 1
    assert SchoolGalleryPhoto.query.filter_by(id=pid).first() is None

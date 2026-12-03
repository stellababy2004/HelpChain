"""Storage security tests; never contact an actual object-storage provider."""
import pytest
from backend.helpchain_backend.src.services import school_object_storage as storage


def test_file_signature_validation():
    assert storage.detect_type(b"%PDF-1.7\\nexample") == "application/pdf"
    assert storage.detect_type(bytes.fromhex("89504e470d0a1a0a") + b"example") == "image/png"
    assert storage.detect_type(bytes.fromhex("ffd8ff") + b"example") == "image/jpeg"
    with pytest.raises(ValueError):
        storage.detect_type(b"<script>alert(1)</script>")


def test_keys_are_private_random_and_school_scoped():
    first = storage.private_object_key(structure_id=3, lesson_id=8, content_type="application/pdf")
    second = storage.private_object_key(structure_id=3, lesson_id=8, content_type="application/pdf")
    assert first.startswith("schools/3/lessons/8/")
    assert first.endswith(".pdf") and first != second
    with pytest.raises(ValueError):
        storage.private_object_key(structure_id=0, lesson_id=8, content_type="application/pdf")


def test_storage_fails_closed_without_credentials(monkeypatch):
    for name in ("SCHOOL_OBJECT_ENDPOINT", "SCHOOL_OBJECT_BUCKET", "SCHOOL_OBJECT_ACCESS_KEY", "SCHOOL_OBJECT_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(storage.SchoolStorageUnavailable):
        storage.upload_private(structure_id=1, lesson_id=2, data=b"%PDF-1.7 test")


def test_rejects_oversize_and_invalid_file_without_upload(monkeypatch):
    monkeypatch.setattr(storage, "_storage_client", lambda: (_ for _ in ()).throw(AssertionError("Must not contact storage")))
    with pytest.raises(ValueError):
        storage.upload_private(structure_id=1, lesson_id=2, data=b"%PDF-" + b"x" * storage.MAX_FILE_BYTES)
    with pytest.raises(ValueError):
        storage.upload_private(structure_id=1, lesson_id=2, data=b"not a PDF")


def test_upload_and_short_lived_download(monkeypatch):
    class FakeClient:
        def __init__(self):
            self.upload = None
        def put_object(self, **kwargs):
            self.upload = kwargs
        def generate_presigned_url(self, operation, Params, ExpiresIn):
            assert operation == "get_object" and ExpiresIn == 120
            assert Params["Bucket"] == "private-school"
            return "https://example.test/temporary"
    client = FakeClient()
    monkeypatch.setattr(storage, "_storage_client", lambda: (client, "private-school"))
    key, mime = storage.upload_private(structure_id=7, lesson_id=4, data=b"%PDF-1.7 test")
    assert mime == "application/pdf"
    assert client.upload["Key"] == key
    assert client.upload["CacheControl"] == "private, no-store"
    assert storage.signed_download_url(key=key) == "https://example.test/temporary"
    with pytest.raises(ValueError):
        storage.signed_download_url(key="../other")

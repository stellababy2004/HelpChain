"""Storage security tests; never contact an actual object-storage provider."""

import pytest
from datetime import UTC, datetime, timedelta
from backend.helpchain_backend.src.services import school_object_storage as storage


def test_file_signature_validation():
    assert storage.detect_type(b"%PDF-1.7\\nexample") == "application/pdf"
    assert (
        storage.detect_type(bytes.fromhex("89504e470d0a1a0a") + b"example")
        == "image/png"
    )
    assert storage.detect_type(bytes.fromhex("ffd8ff") + b"example") == "image/jpeg"
    with pytest.raises(ValueError):
        storage.detect_type(b"<script>alert(1)</script>")


def test_keys_are_private_random_and_school_scoped():
    first = storage.private_object_key(
        structure_id=3, lesson_id=8, content_type="application/pdf"
    )
    second = storage.private_object_key(
        structure_id=3, lesson_id=8, content_type="application/pdf"
    )
    assert first.startswith("schools/3/lessons/8/")
    assert first.endswith(".pdf") and first != second
    with pytest.raises(ValueError):
        storage.private_object_key(
            structure_id=0, lesson_id=8, content_type="application/pdf"
        )


def test_storage_fails_closed_without_credentials(monkeypatch):
    for name in (
        "SCHOOL_OBJECT_ENDPOINT",
        "SCHOOL_OBJECT_BUCKET",
        "SCHOOL_OBJECT_ACCESS_KEY",
        "SCHOOL_OBJECT_SECRET_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(storage.SchoolStorageUnavailable):
        storage.upload_private(structure_id=1, lesson_id=2, data=b"%PDF-1.7 test")


def test_rejects_oversize_and_invalid_file_without_upload(monkeypatch):
    monkeypatch.setattr(
        storage,
        "_storage_client",
        lambda: (_ for _ in ()).throw(AssertionError("Must not contact storage")),
    )
    with pytest.raises(ValueError):
        storage.upload_private(
            structure_id=1, lesson_id=2, data=b"%PDF-" + b"x" * storage.MAX_FILE_BYTES
        )
    with pytest.raises(ValueError):
        storage.upload_private(structure_id=1, lesson_id=2, data=b"not a PDF")


def test_upload_and_short_lived_download(monkeypatch):
    class FakeClient:
        def __init__(self):
            self.upload = None

        def put_object(self, **kwargs):
            self.upload = kwargs

        def generate_presigned_url(self, operation, Params, ExpiresIn):
            assert (
                operation == "get_object"
                and 1 <= ExpiresIn <= storage.MAX_DOWNLOAD_TTL_SECONDS
            )
            assert Params["Bucket"] == "private-school"
            assert Params["ResponseContentDisposition"] == "attachment"
            return "https://example.test/temporary"

    client = FakeClient()
    monkeypatch.setattr(storage, "_storage_client", lambda: (client, "private-school"))
    key, mime = storage.upload_private(
        structure_id=7, lesson_id=4, data=b"%PDF-1.7 test"
    )
    assert mime == "application/pdf"
    assert client.upload["Key"] == key
    assert client.upload["CacheControl"] == "private, no-store"
    assert (
        storage.signed_download_url(structure_id=7, lesson_id=4, key=key)
        == "https://example.test/temporary"
    )
    with pytest.raises(ValueError):
        storage.signed_download_url(structure_id=7, lesson_id=4, key="../other")


def test_signed_url_key_must_match_the_authorized_school_and_lesson(monkeypatch):
    monkeypatch.setattr(
        storage, "_storage_client", lambda: (object(), "private-school")
    )
    key = storage.private_object_key(
        structure_id=7, lesson_id=4, content_type="application/pdf"
    )
    with pytest.raises(ValueError):
        storage.signed_download_url(structure_id=8, lesson_id=4, key=key)
    with pytest.raises(ValueError):
        storage.signed_download_url(structure_id=7, lesson_id=5, key=key)
    with pytest.raises(ValueError):
        storage.signed_download_url(
            structure_id=7, lesson_id=4, key=key, expires_seconds=121
        )


def test_mocked_presigned_url_expires_after_the_120_second_maximum(monkeypatch):
    """Mock-only contract: real R2 expiry must be verified manually in production."""

    class ExpiringMockR2:
        def __init__(self):
            self.issued_at = datetime(2026, 12, 3, tzinfo=UTC)
            self.expires_at = None

        def generate_presigned_url(self, operation, Params, ExpiresIn):
            assert operation == "get_object"
            self.expires_at = self.issued_at + timedelta(seconds=ExpiresIn)
            return "mock-r2://signed-download"

        def fetch(self, url, at):
            assert url == "mock-r2://signed-download"
            if at > self.expires_at:
                raise PermissionError("expired signed URL")
            return b"synthetic file"

    client = ExpiringMockR2()
    monkeypatch.setattr(storage, "_storage_client", lambda: (client, "private-school"))
    key = storage.private_object_key(
        structure_id=7, lesson_id=4, content_type="application/pdf"
    )
    url = storage.signed_download_url(structure_id=7, lesson_id=4, key=key)
    assert client.expires_at - client.issued_at == timedelta(seconds=120)
    assert (
        client.fetch(url, client.issued_at + timedelta(seconds=120))
        == b"synthetic file"
    )
    with pytest.raises(PermissionError, match="expired"):
        client.fetch(url, client.issued_at + timedelta(seconds=121))


def test_inline_image_signed_url_contract(monkeypatch):
    class FakeClient:
        def generate_presigned_url(self, operation, Params, ExpiresIn):
            assert operation == "get_object"
            assert Params["ResponseContentDisposition"] == "inline"
            assert ExpiresIn == 120
            return "https://example.test/image"

    monkeypatch.setattr(
        storage, "_storage_client", lambda: (FakeClient(), "private-school")
    )
    key = storage.private_object_key(
        structure_id=7, lesson_id=4, content_type="image/png"
    )
    assert (
        storage.signed_download_url(structure_id=7, lesson_id=4, key=key, inline=True)
        == "https://example.test/image"
    )
    pdf = storage.private_object_key(
        structure_id=7, lesson_id=4, content_type="application/pdf"
    )
    with pytest.raises(ValueError):
        storage.signed_download_url(structure_id=7, lesson_id=4, key=pdf, inline=True)

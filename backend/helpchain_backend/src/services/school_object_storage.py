"""Private school-only object storage. Never expose bucket objects publicly."""
from __future__ import annotations

import os
import re
import secrets
from urllib.parse import urlsplit

MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_DOWNLOAD_TTL_SECONDS = 120
ALLOWED_TYPES = {
    "application/pdf": (".pdf",),
    "image/png": (".png",),
    "image/jpeg": (".jpg", ".jpeg"),
}
_PRIVATE_KEY_RE = re.compile(
    r"^schools/(?P<structure_id>[1-9][0-9]*)/lessons/"
    r"(?P<lesson_id>[1-9][0-9]*)/[0-9a-f]{48}\.(?:pdf|png|jpg)$"
)


class SchoolStorageUnavailable(RuntimeError):
    pass


def detect_type(data: bytes) -> str:
    if data.startswith(b"%PDF-"):
        return "application/pdf"
    if data.startswith(bytes.fromhex("89504e470d0a1a0a")):
        return "image/png"
    if data.startswith(bytes.fromhex("ffd8ff")):
        return "image/jpeg"
    raise ValueError("Unsupported file signature")


def private_object_key(*, structure_id: int, lesson_id: int, content_type: str) -> str:
    if type(structure_id) is not int or type(lesson_id) is not int or structure_id <= 0 or lesson_id <= 0:
        raise ValueError("Invalid school or lesson")
    extension = ALLOWED_TYPES[content_type][0]
    return f"schools/{structure_id}/lessons/{lesson_id}/{secrets.token_hex(24)}{extension}"


def validate_private_object_key(*, structure_id: int, lesson_id: int, key: str) -> None:
    """Accept only a generated key belonging to the requested school lesson."""
    if type(structure_id) is not int or type(lesson_id) is not int:
        raise ValueError("Invalid school or lesson")
    match = _PRIVATE_KEY_RE.fullmatch(key)
    if (match is None or int(match["structure_id"]) != structure_id
            or int(match["lesson_id"]) != lesson_id):
        raise ValueError("Invalid private object key")


def _storage_client():
    endpoint = os.environ.get("SCHOOL_OBJECT_ENDPOINT", "").strip()
    bucket = os.environ.get("SCHOOL_OBJECT_BUCKET", "").strip()
    access = os.environ.get("SCHOOL_OBJECT_ACCESS_KEY", "").strip()
    secret = os.environ.get("SCHOOL_OBJECT_SECRET_KEY", "").strip()
    if not all((endpoint, bucket, access, secret)):
        raise SchoolStorageUnavailable("School object storage not configured")
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise SchoolStorageUnavailable("School object storage requires a trusted HTTPS endpoint")
    import boto3
    client = boto3.client(
        "s3", endpoint_url=endpoint, aws_access_key_id=access,
        aws_secret_access_key=secret, region_name=os.environ.get("SCHOOL_OBJECT_REGION", "auto"),
    )
    return client, bucket


def upload_private(*, structure_id: int, lesson_id: int, data: bytes) -> tuple[str, str]:
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("Invalid file size")
    content_type = detect_type(data)
    key = private_object_key(structure_id=structure_id, lesson_id=lesson_id, content_type=content_type)
    client, bucket = _storage_client()
    client.put_object(
        Bucket=bucket, Key=key, Body=data, ContentType=content_type,
        CacheControl="private, no-store",
    )
    return key, content_type


def signed_download_url(*, structure_id: int, lesson_id: int, key: str,
                        expires_seconds: int = MAX_DOWNLOAD_TTL_SECONDS, inline: bool = False) -> str:
    if not 1 <= expires_seconds <= MAX_DOWNLOAD_TTL_SECONDS:
        raise ValueError("Invalid object expiry")
    validate_private_object_key(structure_id=structure_id, lesson_id=lesson_id, key=key)
    if inline and not key.endswith((".png", ".jpg")):
        raise ValueError("Inline display requires an image")
    client, bucket = _storage_client()
    return client.generate_presigned_url(
        "get_object", Params={"Bucket": bucket, "Key": key,
                              "ResponseContentDisposition": "inline" if inline else "attachment"},
        ExpiresIn=expires_seconds,
    )


def delete_private(*, structure_id: int, lesson_id: int, key: str) -> None:
    """Best-effort cleanup used only after a database write failed."""
    validate_private_object_key(structure_id=structure_id, lesson_id=lesson_id, key=key)
    client, bucket = _storage_client()
    client.delete_object(Bucket=bucket, Key=key)


def read_private_pdf(*, structure_id: int, lesson_id: int, key: str) -> bytes:
    """Fetch bounded private PDF bytes after caller has authorized class membership."""
    validate_private_object_key(structure_id=structure_id, lesson_id=lesson_id, key=key)
    if not key.endswith('.pdf'):
        raise ValueError('Not a PDF')
    client, bucket = _storage_client()
    try:
        obj = client.get_object(Bucket=bucket, Key=key)
        if int(obj.get('ContentLength', MAX_FILE_BYTES + 1)) > MAX_FILE_BYTES:
            raise SchoolStorageUnavailable('Object too large')
        data = obj['Body'].read(MAX_FILE_BYTES + 1)
    except SchoolStorageUnavailable:
        raise
    except Exception as exc:
        raise SchoolStorageUnavailable('Private PDF read failed') from exc
    if len(data) > MAX_FILE_BYTES or detect_type(data) != 'application/pdf':
        raise SchoolStorageUnavailable('Invalid private PDF')
    return data

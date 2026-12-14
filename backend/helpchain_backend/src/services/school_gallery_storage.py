"""Private gallery objects use a namespace distinct from lesson files."""

import re
import secrets
from io import BytesIO

from PIL import Image, ImageOps

from .school_object_storage import MAX_FILE_BYTES, _storage_client, detect_type

_KEY = re.compile(
    r"schools/([1-9][0-9]*)/gallery/([1-9][0-9]*)/[0-9a-f]{48}\.(png|jpg)"
)


def validate_key(structure_id, album_id, key):
    match = _KEY.fullmatch(key)
    if (
        type(structure_id) is not int
        or type(album_id) is not int
        or match is None
        or int(match[1]) != structure_id
        or int(match[2]) != album_id
    ):
        raise ValueError("Invalid gallery object key")


def sanitize_photo(data):
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("Invalid image size")
    try:
        with Image.open(BytesIO(data), formats=["PNG", "JPEG"]) as image:
            if (
                image.width * image.height > 12000000
                or getattr(image, "n_frames", 1) != 1
            ):
                raise ValueError("Invalid image dimensions or frames")
            image.load()
            oriented = ImageOps.exif_transpose(image)
            mode = "RGBA" if image.format == "PNG" else "RGB"
            clean = Image.new(mode, oriented.size)
            clean.paste(oriented.convert(mode))
            output = BytesIO()
            clean.save(output, format=image.format)
            result = output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("Invalid image") from exc
    if len(result) > MAX_FILE_BYTES:
        raise ValueError("Invalid processed image size")
    return result


def prepare_photo(structure_id, album_id, data):
    if not data or len(data) > MAX_FILE_BYTES:
        raise ValueError("Invalid image size")
    data = sanitize_photo(data)
    kind = detect_type(data)
    if kind not in ("image/png", "image/jpeg"):
        raise ValueError("Images only")
    extension = "png" if kind == "image/png" else "jpg"
    key = (
        f"schools/{structure_id}/gallery/{album_id}/{secrets.token_hex(24)}.{extension}"
    )
    validate_key(structure_id, album_id, key)
    return key, kind, data


def store_prepared_photo(structure_id, album_id, key, kind, data):
    validate_key(structure_id, album_id, key)
    client, bucket = _storage_client()
    client.put_object(
        Bucket=bucket,
        Key=key,
        Body=data,
        ContentType=kind,
        CacheControl="private, no-store",
    )
    return key, kind, len(data)


def photo_url(structure_id, album_id, key):
    validate_key(structure_id, album_id, key)
    client, bucket = _storage_client()
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": bucket, "Key": key, "ResponseContentDisposition": "inline"},
        ExpiresIn=120,
    )


def delete_photo_object(structure_id, album_id, key):
    validate_key(structure_id, album_id, key)
    client, bucket = _storage_client()
    client.delete_object(Bucket=bucket, Key=key)


def upload_photo(structure_id, album_id, data):
    key, kind, prepared = prepare_photo(structure_id, album_id, data)
    return store_prepared_photo(structure_id, album_id, key, kind, prepared)

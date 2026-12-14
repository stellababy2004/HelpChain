"""Recoverable private gallery uploads."""

from datetime import UTC, datetime

from backend.extensions import db

from ..models.school_gallery import SchoolGalleryAlbum, SchoolGalleryPhoto
from .school_gallery_storage import prepare_photo, store_prepared_photo


def save_gallery_photo(structure_id, album_id, label, data):
    key, kind, prepared = prepare_photo(structure_id, album_id, data)

    photo = SchoolGalleryPhoto(
        structure_id=structure_id,
        album_id=album_id,
        label=label,
        object_key=key,
        content_type=kind,
        size_bytes=len(prepared),
        upload_pending=True,
    )

    db.session.add(photo)
    db.session.flush()
    photo_id = photo.id
    db.session.commit()

    try:
        album = (
            SchoolGalleryAlbum.query.filter_by(id=album_id, structure_id=structure_id)
            .with_for_update()
            .one()
        )

        photo = (
            SchoolGalleryPhoto.query.filter_by(
                id=photo_id,
                structure_id=structure_id,
                album_id=album_id,
                upload_pending=True,
                deletion_requested_at=None,
            )
            .with_for_update()
            .one()
        )

        if album.published_at is not None:
            raise RuntimeError("Album already published")

        store_prepared_photo(structure_id, album_id, key, kind, prepared)

        photo.upload_pending = False
        db.session.commit()

    except Exception:
        db.session.rollback()

        photo = (
            SchoolGalleryPhoto.query.filter_by(
                id=photo_id,
                structure_id=structure_id,
                album_id=album_id,
                upload_pending=True,
            )
            .with_for_update()
            .first()
        )

        if photo is not None:
            photo.deletion_requested_at = datetime.now(UTC)
            db.session.commit()

        raise

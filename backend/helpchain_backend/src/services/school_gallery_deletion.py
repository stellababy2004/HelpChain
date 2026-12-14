"""Retryable deletion: hide first, remove private object, then remove row."""

from datetime import UTC, datetime

from backend.extensions import db

from .school_gallery_storage import delete_photo_object


def remove_photo(photo):
    # Caller holds the album lock. Refresh after waiting for any upload.
    from ..models.school_gallery import SchoolGalleryPhoto

    photo = (
        SchoolGalleryPhoto.query.filter_by(
            id=photo.id, structure_id=photo.structure_id, album_id=photo.album_id
        )
        .populate_existing()
        .with_for_update()
        .one()
    )
    if photo.deletion_requested_at is None:
        photo.deletion_requested_at = datetime.now(UTC)
        db.session.commit()
    delete_photo_object(photo.structure_id, photo.album_id, photo.object_key)
    db.session.delete(photo)
    db.session.commit()

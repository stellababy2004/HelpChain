"""Private school albums, independent of lessons."""

from datetime import UTC, datetime

from backend.extensions import db


class SchoolGalleryAlbum(db.Model):
    __tablename__ = "school_gallery_albums"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    class_id = db.Column(
        db.Integer, db.ForeignKey("school_classes.id"), nullable=True, index=True
    )
    created_by_admin_id = db.Column(
        db.Integer, db.ForeignKey("admin_users.id"), nullable=True
    )
    created_by_teacher_id = db.Column(
        db.Integer, db.ForeignKey("school_teachers.id"), nullable=True
    )
    title = db.Column(db.String(200), nullable=False)
    published_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    __table_args__ = (
        db.CheckConstraint("length(trim(title)) > 0", name="ck_gallery_album_title"),
        db.CheckConstraint(
            "(created_by_admin_id IS NOT NULL AND created_by_teacher_id IS NULL) OR "
            "(created_by_admin_id IS NULL AND created_by_teacher_id IS NOT NULL AND class_id IS NOT NULL)",
            name="ck_gallery_album_author",
        ),
        db.UniqueConstraint("structure_id", "id", name="uq_gallery_album_structure_id"),
    )


class SchoolGalleryPhoto(db.Model):
    __tablename__ = "school_gallery_photos"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    album_id = db.Column(db.Integer, nullable=False, index=True)
    deletion_requested_at = db.Column(db.DateTime(timezone=True), nullable=True)
    upload_pending = db.Column(db.Boolean, nullable=False, default=False)
    label = db.Column(db.String(200), nullable=False)
    object_key = db.Column(db.String(256), nullable=False, unique=True)
    content_type = db.Column(db.String(100), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["structure_id", "album_id"],
            ["school_gallery_albums.structure_id", "school_gallery_albums.id"],
            name="fk_gallery_photo_album",
        ),
        db.CheckConstraint(
            "content_type IN ('image/png','image/jpeg')", name="ck_gallery_photo_type"
        ),
        db.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760", name="ck_gallery_photo_size"
        ),
    )

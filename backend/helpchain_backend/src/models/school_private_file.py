"""Metadata for school-only private lesson files; never store public URLs."""

from datetime import UTC, datetime

from backend.extensions import db


class SchoolPrivateLessonFile(db.Model):
    __tablename__ = "school_private_lesson_files"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    lesson_id = db.Column(
        db.Integer,
        db.ForeignKey("school_lessons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by_teacher_id = db.Column(
        db.Integer, db.ForeignKey("school_teachers.id"), nullable=False
    )
    label = db.Column(db.String(200), nullable=False)
    object_key = db.Column(db.String(256), nullable=False, unique=True)
    content_type = db.Column(db.String(100), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

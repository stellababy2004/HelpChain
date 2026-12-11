"""Durable private object deletion outbox, independent of deleted lesson rows."""

from datetime import UTC, datetime

from backend.extensions import db


class SchoolFileDeletion(db.Model):
    __tablename__ = "school_file_deletions"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    lesson_id = db.Column(db.Integer, nullable=False)
    object_key = db.Column(db.String(256), nullable=False, unique=True)
    status = db.Column(db.String(16), nullable=False, default="pending")
    attempts = db.Column(db.Integer, nullable=False, default=0)
    next_attempt_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    created_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

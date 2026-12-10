"""Class-based school lessons, isolated from production HelpChain."""

from __future__ import annotations

from datetime import UTC, datetime

from backend.extensions import db


def _now():
    return datetime.now(UTC)


class SchoolClass(db.Model):
    """School-specific class; no child identity is stored."""

    __tablename__ = "school_classes"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    name = db.Column(db.String(120), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)
    __table_args__ = (
        db.UniqueConstraint(
            "structure_id", "name", name="uq_school_class_structure_name"
        ),
    )


class SchoolLesson(db.Model):
    """Teacher-authored lessons; unpublished items must never appear to parents."""

    __tablename__ = "school_lessons"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    class_id = db.Column(
        db.Integer,
        db.ForeignKey("school_classes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    created_by_admin_id = db.Column(
        db.Integer, db.ForeignKey("admin_users.id"), nullable=True
    )
    created_by_teacher_id = db.Column(
        db.Integer, db.ForeignKey("school_teachers.id"), nullable=True
    )
    subject = db.Column(db.String(120), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    summary = db.Column(db.Text, nullable=True)
    homework = db.Column(db.Text, nullable=True)
    lesson_date = db.Column(db.Date(), nullable=False, index=True)
    published_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)
    __table_args__ = (
        db.CheckConstraint("length(trim(title)) > 0", name="ck_school_lesson_title"),
        db.CheckConstraint(
            "(created_by_admin_id IS NOT NULL AND created_by_teacher_id IS NULL) OR (created_by_admin_id IS NULL AND created_by_teacher_id IS NOT NULL)",
            name="ck_school_lesson_author_exactly_one",
        ),
    )


class SchoolLessonResource(db.Model):
    """Reference to a resource; file uploads and external links require separate review."""

    __tablename__ = "school_lesson_resources"
    id = db.Column(db.Integer, primary_key=True)
    lesson_id = db.Column(
        db.Integer,
        db.ForeignKey("school_lessons.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label = db.Column(db.String(200), nullable=False)
    resource_url = db.Column(db.String(2048), nullable=False)

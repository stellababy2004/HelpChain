"""Private parent-scoped annotations; no child identity is stored."""

from datetime import UTC, datetime

from backend.extensions import db


class SchoolLessonAnnotation(db.Model):
    __tablename__ = "school_lesson_annotations"

    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    lesson_file_id = db.Column(
        db.Integer,
        db.ForeignKey("school_private_lesson_files.id", ondelete="CASCADE"),
        nullable=False,
    )
    parent_contact_id = db.Column(
        db.Integer,
        db.ForeignKey("parent_contacts.id", ondelete="CASCADE"),
        nullable=False,
    )
    strokes_json = db.Column(db.Text, nullable=False, default="{}")
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    __table_args__ = (
        db.UniqueConstraint(
            "lesson_file_id",
            "parent_contact_id",
            name="uq_school_annotation_file_parent",
        ),
    )


class SchoolTeacherLessonAnnotation(db.Model):
    __tablename__ = "school_teacher_lesson_annotations"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    lesson_file_id = db.Column(
        db.Integer,
        db.ForeignKey("school_private_lesson_files.id", ondelete="CASCADE"),
        nullable=False,
    )
    teacher_id = db.Column(
        db.Integer,
        db.ForeignKey("school_teachers.id", ondelete="CASCADE"),
        nullable=False,
    )
    strokes_json = db.Column(db.Text, nullable=False, default="{}")
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    __table_args__ = (
        db.UniqueConstraint(
            "lesson_file_id",
            "teacher_id",
            name="uq_school_teacher_annotation_file_teacher",
        ),
    )

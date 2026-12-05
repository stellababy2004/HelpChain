"""Teacher-managed class events, separate from admin-to-parent announcements."""
from datetime import UTC, datetime

from backend.extensions import db


class SchoolTeacherClassEvent(db.Model):
    __tablename__ = "school_teacher_class_events"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True)
    class_id = db.Column(db.Integer, db.ForeignKey("school_classes.id"), nullable=False, index=True)
    created_by_teacher_id = db.Column(db.Integer, db.ForeignKey("school_teachers.id"), nullable=False)
    title = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(20), nullable=False)
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))
    __table_args__ = (
        db.ForeignKeyConstraint(
            ["structure_id", "class_id"], ["school_classes.structure_id", "school_classes.id"],
            name="fk_teacher_event_structure_class",
        ),
        db.ForeignKeyConstraint(
            ["structure_id", "created_by_teacher_id"], ["school_teachers.structure_id", "school_teachers.id"],
            name="fk_teacher_event_structure_teacher",
        ),
        db.CheckConstraint("kind IN ('exam','holiday','meeting','other')", name="ck_teacher_event_kind"),
    )

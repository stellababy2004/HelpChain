"""School-scoped teacher identities, one-time access tokens and class grants."""
from datetime import UTC, datetime, timezone

from backend.extensions import db


class SchoolTeacher(db.Model):
    __tablename__ = "school_teachers"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True)
    email = db.Column(db.String(254), nullable=False)
    display_name = db.Column(db.String(160), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=False)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_invitation_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    __table_args__ = (
        db.UniqueConstraint("structure_id", "email", name="uq_school_teacher_email"),
        db.UniqueConstraint("structure_id", "id", name="uq_school_teachers_structure_id"),
    )


class SchoolTeacherClassGrant(db.Model):
    __tablename__ = "school_teacher_class_grants"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("school_teachers.id", ondelete="CASCADE"), nullable=False)
    class_id = db.Column(db.Integer, db.ForeignKey("school_classes.id", ondelete="CASCADE"), nullable=False)
    __table_args__ = (db.UniqueConstraint("teacher_id", "class_id", name="uq_school_teacher_class_grant"),)


class SchoolTeacherAccessToken(db.Model):
    __tablename__ = "school_teacher_access_tokens"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("school_teachers.id", ondelete="CASCADE"), nullable=False)
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC))
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True)

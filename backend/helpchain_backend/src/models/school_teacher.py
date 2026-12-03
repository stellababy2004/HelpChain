"""School-scoped teacher identities and class grants (no admin privileges)."""
from backend.extensions import db


class SchoolTeacher(db.Model):
    __tablename__ = "school_teachers"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True)
    email = db.Column(db.String(254), nullable=False)
    display_name = db.Column(db.String(160), nullable=False)
    is_active = db.Column(db.Boolean, nullable=False, default=False)
    __table_args__ = (db.UniqueConstraint("structure_id", "email", name="uq_school_teacher_email"),)


class SchoolTeacherClassGrant(db.Model):
    __tablename__ = "school_teacher_class_grants"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey("school_teachers.id", ondelete="CASCADE"), nullable=False)
    class_id = db.Column(db.Integer, db.ForeignKey("school_classes.id", ondelete="CASCADE"), nullable=False)
    __table_args__ = (db.UniqueConstraint("teacher_id", "class_id", name="uq_school_teacher_class_grant"),)

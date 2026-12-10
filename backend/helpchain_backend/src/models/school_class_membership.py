"""Scoped class membership for existing parent contacts, no student data."""

from backend.extensions import db


class SchoolClassParentMembership(db.Model):
    __tablename__ = "school_class_parent_memberships"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    class_id = db.Column(
        db.Integer,
        db.ForeignKey("school_classes.id", ondelete="CASCADE"),
        nullable=False,
    )
    parent_contact_id = db.Column(
        db.Integer,
        db.ForeignKey("parent_contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    __table_args__ = (
        db.UniqueConstraint(
            "class_id", "parent_contact_id", name="uq_school_class_parent_membership"
        ),
    )

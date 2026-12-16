"""Tenant-scoped, minimal parent communication data model."""

from __future__ import annotations

from datetime import UTC, datetime

from backend.extensions import db


def _now():
    return datetime.now(UTC)


class ParentContact(db.Model):
    __tablename__ = "parent_contacts"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    email = db.Column(db.String(255), nullable=False)
    preferred_locale = db.Column(
        db.String(8), nullable=False, default="fr", server_default="fr"
    )
    is_active = db.Column(
        db.Boolean, nullable=False, default=True, server_default=db.true()
    )
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)
    last_invitation_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    deleted_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    retention_until = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)
    updated_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=_now, onupdate=_now
    )
    __table_args__ = (
        db.UniqueConstraint(
            "structure_id", "email", name="uq_parent_contacts_structure_email"
        ),
    )


class ParentAccessToken(db.Model):
    __tablename__ = "parent_access_tokens"
    id = db.Column(db.Integer, primary_key=True)
    parent_contact_id = db.Column(
        db.Integer,
        db.ForeignKey("parent_contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), nullable=False, unique=True, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    used_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)


class SchoolAnnouncement(db.Model):
    __tablename__ = "school_announcements"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    created_by_admin_id = db.Column(
        db.Integer, db.ForeignKey("admin_users.id"), nullable=False
    )
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    published_at = db.Column(
        db.DateTime(timezone=True), nullable=False, default=_now, index=True
    )
    expires_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)


class AnnouncementRecipient(db.Model):
    __tablename__ = "announcement_recipients"
    id = db.Column(db.Integer, primary_key=True)
    announcement_id = db.Column(
        db.Integer,
        db.ForeignKey("school_announcements.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_contact_id = db.Column(
        db.Integer,
        db.ForeignKey("parent_contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    acknowledged_at = db.Column(db.DateTime(timezone=True), nullable=True, index=True)
    __table_args__ = (
        db.UniqueConstraint(
            "announcement_id", "parent_contact_id", name="uq_announcement_recipient"
        ),
    )


class SchoolEvent(db.Model):
    __tablename__ = "school_events"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    created_by_admin_id = db.Column(
        db.Integer, db.ForeignKey("admin_users.id"), nullable=False
    )
    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=True)
    # NULL for legacy recipient-only events; school/class scopes are explicit.
    audience_scope = db.Column(db.String(16), nullable=True)
    starts_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    ends_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=_now)


class SchoolEventClass(db.Model):
    __tablename__ = "school_event_classes"
    id = db.Column(db.Integer, primary_key=True)
    structure_id = db.Column(
        db.Integer, db.ForeignKey("structures.id"), nullable=False, index=True
    )
    event_id = db.Column(
        db.Integer,
        db.ForeignKey("school_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    class_id = db.Column(
        db.Integer,
        db.ForeignKey("school_classes.id", ondelete="CASCADE"),
        nullable=False,
    )
    __table_args__ = (
        db.UniqueConstraint("event_id", "class_id", name="uq_school_event_class"),
        db.ForeignKeyConstraint(
            ["structure_id", "class_id"],
            ["school_classes.structure_id", "school_classes.id"],
            name="fk_school_event_class_tenant",
        ),
    )


class EventRecipient(db.Model):
    __tablename__ = "school_event_recipients"
    id = db.Column(db.Integer, primary_key=True)
    event_id = db.Column(
        db.Integer,
        db.ForeignKey("school_events.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    parent_contact_id = db.Column(
        db.Integer,
        db.ForeignKey("parent_contacts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    response = db.Column(db.String(3), nullable=True)
    responded_at = db.Column(db.DateTime(timezone=True), nullable=True)
    __table_args__ = (
        db.UniqueConstraint(
            "event_id", "parent_contact_id", name="uq_school_event_recipient"
        ),
    )

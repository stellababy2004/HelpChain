"""Add isolated tenant-scoped parent communication tables."""
import sqlalchemy as sa
from alembic import op

revision = "20261130_1200"
down_revision = "20261119_1200"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("parent_contacts", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False), sa.Column("email", sa.String(255), nullable=False), sa.Column("preferred_locale", sa.String(8), nullable=False, server_default="fr"), sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()), sa.Column("deleted_at", sa.DateTime(timezone=True)), sa.Column("retention_until", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint("structure_id", "email", name="uq_parent_contacts_structure_email"))
    op.create_index("ix_parent_contacts_structure", "parent_contacts", ["structure_id"])
    op.create_table("parent_access_tokens", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("parent_contact_id", sa.Integer(), sa.ForeignKey("parent_contacts.id", ondelete="CASCADE"), nullable=False), sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False), sa.Column("token_hash", sa.String(64), nullable=False, unique=True), sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False), sa.Column("used_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("school_announcements", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False), sa.Column("created_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id"), nullable=False), sa.Column("title", sa.String(200), nullable=False), sa.Column("body", sa.Text(), nullable=False), sa.Column("published_at", sa.DateTime(timezone=True), nullable=False), sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.create_table("announcement_recipients", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("announcement_id", sa.Integer(), sa.ForeignKey("school_announcements.id", ondelete="CASCADE"), nullable=False), sa.Column("parent_contact_id", sa.Integer(), sa.ForeignKey("parent_contacts.id", ondelete="CASCADE"), nullable=False), sa.Column("acknowledged_at", sa.DateTime(timezone=True)), sa.UniqueConstraint("announcement_id", "parent_contact_id", name="uq_announcement_recipient"))
    op.create_table("school_events", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False), sa.Column("created_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id"), nullable=False), sa.Column("title", sa.String(200), nullable=False), sa.Column("description", sa.Text()), sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False), sa.Column("ends_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_table("school_event_recipients", sa.Column("id", sa.Integer(), primary_key=True), sa.Column("event_id", sa.Integer(), sa.ForeignKey("school_events.id", ondelete="CASCADE"), nullable=False), sa.Column("parent_contact_id", sa.Integer(), sa.ForeignKey("parent_contacts.id", ondelete="CASCADE"), nullable=False), sa.Column("response", sa.String(3)), sa.Column("responded_at", sa.DateTime(timezone=True)), sa.UniqueConstraint("event_id", "parent_contact_id", name="uq_school_event_recipient"))


def downgrade():
    op.drop_table("school_event_recipients"); op.drop_table("school_events"); op.drop_table("announcement_recipients"); op.drop_table("school_announcements"); op.drop_table("parent_access_tokens"); op.drop_index("ix_parent_contacts_structure", table_name="parent_contacts"); op.drop_table("parent_contacts")

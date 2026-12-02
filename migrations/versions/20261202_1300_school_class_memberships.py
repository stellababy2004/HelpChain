"""Assign existing parent contacts to school classes without child records."""
import sqlalchemy as sa
from alembic import op

revision = "20261202_1300"
down_revision = "20261202_1200"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table("school_class_parent_memberships",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("class_id", sa.Integer(), sa.ForeignKey("school_classes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("parent_contact_id", sa.Integer(), sa.ForeignKey("parent_contacts.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("class_id", "parent_contact_id", name="uq_school_class_parent_membership"))
    op.create_index("ix_school_memberships_structure", "school_class_parent_memberships", ["structure_id"])
    op.create_index("ix_school_memberships_parent", "school_class_parent_memberships", ["parent_contact_id"])

def downgrade():
    op.drop_index("ix_school_memberships_parent", table_name="school_class_parent_memberships")
    op.drop_index("ix_school_memberships_structure", table_name="school_class_parent_memberships")
    op.drop_table("school_class_parent_memberships")

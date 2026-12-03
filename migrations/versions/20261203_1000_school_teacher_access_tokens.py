"""One-use, hashed school teacher sign-in tokens."""
import sqlalchemy as sa
from alembic import op

revision = "20261203_1000"
down_revision = "20261203_0900"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_teacher_access_tokens",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("teacher_id", sa.Integer(), sa.ForeignKey("school_teachers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("token_hash", name="uq_school_teacher_access_token_hash"),
    )
    op.create_index("ix_school_teacher_access_tokens_structure_id", "school_teacher_access_tokens", ["structure_id"])
    op.create_index("ix_school_teacher_access_tokens_token_hash", "school_teacher_access_tokens", ["token_hash"])


def downgrade():
    op.drop_index("ix_school_teacher_access_tokens_token_hash", table_name="school_teacher_access_tokens")
    op.drop_index("ix_school_teacher_access_tokens_structure_id", table_name="school_teacher_access_tokens")
    op.drop_table("school_teacher_access_tokens")

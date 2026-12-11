"""Durable private school object deletion outbox."""

import sqlalchemy as sa
from alembic import op

revision = "20261211_1200"
down_revision = "20261208_1300"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_file_deletions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False
        ),
        sa.Column("lesson_id", sa.Integer(), nullable=False),
        sa.Column("object_key", sa.String(256), nullable=False, unique=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_school_file_deletions_structure_id",
        "school_file_deletions",
        ["structure_id"],
    )


def downgrade():
    op.drop_index(
        "ix_school_file_deletions_structure_id", table_name="school_file_deletions"
    )
    op.drop_table("school_file_deletions")

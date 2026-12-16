"""Track verified teacher login and accepted admin invitation timestamps."""

import sqlalchemy as sa
from alembic import op

revision = "20261216_1200"
down_revision = "20261214_1200"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "school_teachers",
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "school_teachers",
        sa.Column("last_invitation_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("school_teachers", "last_invitation_sent_at")
    op.drop_column("school_teachers", "last_login_at")

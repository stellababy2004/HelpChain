"""Track verified parent login and accepted access link timestamps."""

import sqlalchemy as sa
from alembic import op

revision = "20261216_1300"
down_revision = "20261216_1200"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "parent_contacts",
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "parent_contacts",
        sa.Column("last_invitation_sent_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_column("parent_contacts", "last_invitation_sent_at")
    op.drop_column("parent_contacts", "last_login_at")

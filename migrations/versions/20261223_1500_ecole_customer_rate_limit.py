from alembic import op
import sqlalchemy as sa

revision = "20261223_1500"
down_revision = "20261223_1400"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ecole_customer_rate_limit",
        sa.Column("bucket", sa.String(100), primary_key=True),
        sa.Column("window_id", sa.Integer(), primary_key=True),
        sa.Column("hits", sa.Integer(), nullable=False),
    )


def downgrade():
    raise RuntimeError("Quota history downgrade blocked")

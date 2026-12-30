from alembic import op
import sqlalchemy as sa

revision = "20261223_1400"
down_revision = "20261219_1200"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ecole_customer_sales_queue",
        sa.Column("request_id", sa.String(32), primary_key=True),
        sa.Column("digest", sa.String(64), nullable=False, unique=True),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("retention_until", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('REVIEW_REQUIRED','APPROVED','REJECTED')",
            name="ck_ecole_customer_review_status",
        ),
    )
    op.create_table(
        "ecole_customer_sales_review_audit",
        sa.Column("event_id", sa.String(32), primary_key=True),
        sa.Column(
            "request_id",
            sa.String(32),
            sa.ForeignKey(
                "ecole_customer_sales_queue.request_id",
                ondelete="CASCADE",
            ),
            nullable=False,
        ),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("decision", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "decision IN ('APPROVED','REJECTED')",
            name="ck_ecole_customer_review_decision",
        ),
    )


def downgrade():
    raise RuntimeError("Destructive downgrade blocked")

"""Admin school events: school-wide or selected classes; preserve legacy recipients."""

import sqlalchemy as sa
from alembic import op

revision = "20261207_1200"
down_revision = "20261205_1200"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("school_events") as batch:
        batch.add_column(sa.Column("audience_scope", sa.String(16), nullable=True))
    op.create_table(
        "school_event_classes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False
        ),
        sa.Column(
            "event_id",
            sa.Integer(),
            sa.ForeignKey("school_events.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "class_id",
            sa.Integer(),
            sa.ForeignKey("school_classes.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["structure_id", "class_id"],
            ["school_classes.structure_id", "school_classes.id"],
            name="fk_school_event_class_tenant",
        ),
        sa.UniqueConstraint("event_id", "class_id", name="uq_school_event_class"),
    )
    op.create_index(
        "ix_school_event_classes_structure_id", "school_event_classes", ["structure_id"]
    )


def downgrade():
    op.drop_index(
        "ix_school_event_classes_structure_id", table_name="school_event_classes"
    )
    op.drop_table("school_event_classes")
    with op.batch_alter_table("school_events") as batch:
        batch.drop_column("audience_scope")

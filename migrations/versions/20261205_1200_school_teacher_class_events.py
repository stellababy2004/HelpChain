"""Teacher-only class calendar events, no parent notifications."""
import sqlalchemy as sa
from alembic import op

revision = "20261205_1200"
down_revision = "20261203_1300"
branch_labels = None
depends_on = None


def upgrade():
    # PostgreSQL requires an exact UNIQUE target for the composite tenant FK.
    # Earlier school migrations only declared UNIQUE(structure_id, name).
    bind = op.get_bind()
    unique_targets = {
        tuple(constraint.get("column_names") or ())
        for constraint in sa.inspect(bind).get_unique_constraints("school_classes")
    }
    if ("structure_id", "id") not in unique_targets:
        if bind.dialect.name == "sqlite":
            with op.batch_alter_table("school_classes", recreate="always") as batch_op:
                batch_op.create_unique_constraint(
                    "uq_school_classes_structure_id", ["structure_id", "id"]
                )
        else:
            op.create_unique_constraint(
                "uq_school_classes_structure_id", "school_classes", ["structure_id", "id"]
            )

    op.create_table(
        "school_teacher_class_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("class_id", sa.Integer(), nullable=False),
        sa.Column("created_by_teacher_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["structure_id", "class_id"], ["school_classes.structure_id", "school_classes.id"],
            name="fk_teacher_event_structure_class",
        ),
        sa.ForeignKeyConstraint(
            ["structure_id", "created_by_teacher_id"], ["school_teachers.structure_id", "school_teachers.id"],
            name="fk_teacher_event_structure_teacher",
        ),
        sa.CheckConstraint("kind IN ('exam','holiday','meeting','other')", name="ck_teacher_event_kind"),
    )
    op.create_index("ix_teacher_event_structure", "school_teacher_class_events", ["structure_id"])
    op.create_index("ix_teacher_event_class", "school_teacher_class_events", ["class_id"])
    op.create_index("ix_teacher_event_starts", "school_teacher_class_events", ["starts_at"])


def downgrade():
    op.drop_index("ix_teacher_event_starts", table_name="school_teacher_class_events")
    op.drop_index("ix_teacher_event_class", table_name="school_teacher_class_events")
    op.drop_index("ix_teacher_event_structure", table_name="school_teacher_class_events")
    op.drop_table("school_teacher_class_events")

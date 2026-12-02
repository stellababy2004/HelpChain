"""Add class-based missed lessons schema, without student personal data."""
import sqlalchemy as sa
from alembic import op

revision = "20261202_1200"
down_revision = "20261130_1200"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("school_classes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("structure_id", "name", name="uq_school_class_structure_name"))
    op.create_index("ix_school_classes_structure_id", "school_classes", ["structure_id"])
    op.create_table("school_lessons",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("class_id", sa.Integer(), sa.ForeignKey("school_classes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id"), nullable=False),
        sa.Column("subject", sa.String(120), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("summary", sa.Text()),
        sa.Column("homework", sa.Text()),
        sa.Column("lesson_date", sa.Date(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(trim(title)) > 0", name="ck_school_lesson_title"))
    for col in ("structure_id", "class_id", "lesson_date"):
        op.create_index("ix_school_lessons_" + col, "school_lessons", [col])
    op.create_table("school_lesson_resources",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("lesson_id", sa.Integer(), sa.ForeignKey("school_lessons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("resource_url", sa.String(2048), nullable=False))
    op.create_index("ix_school_lesson_resources_lesson_id", "school_lesson_resources", ["lesson_id"])


def downgrade():
    op.drop_index("ix_school_lesson_resources_lesson_id", table_name="school_lesson_resources")
    op.drop_table("school_lesson_resources")
    for col in ("structure_id", "class_id", "lesson_date"):
        op.drop_index("ix_school_lessons_" + col, table_name="school_lessons")
    op.drop_table("school_lessons")
    op.drop_index("ix_school_classes_structure_id", table_name="school_classes")
    op.drop_table("school_classes")

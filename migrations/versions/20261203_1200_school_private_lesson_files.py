"""Private file metadata for the isolated school application."""
import sqlalchemy as sa
from alembic import op

revision = "20261203_1200"
down_revision = "20261203_1100"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_private_lesson_files",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("lesson_id", sa.Integer(), sa.ForeignKey("school_lessons.id", ondelete="CASCADE"), nullable=False),
        sa.Column("uploaded_by_teacher_id", sa.Integer(), sa.ForeignKey("school_teachers.id"), nullable=False),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("object_key", sa.String(256), nullable=False, unique=True),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("size_bytes > 0 AND size_bytes <= 10485760", name="ck_school_private_file_size"),
    )
    op.create_index("ix_school_private_file_structure", "school_private_lesson_files", ["structure_id"])
    op.create_index("ix_school_private_file_lesson", "school_private_lesson_files", ["lesson_id"])


def downgrade():
    op.drop_index("ix_school_private_file_lesson", table_name="school_private_lesson_files")
    op.drop_index("ix_school_private_file_structure", table_name="school_private_lesson_files")
    op.drop_table("school_private_lesson_files")

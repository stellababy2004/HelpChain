"""Private teacher-scoped lesson annotations."""

import sqlalchemy as sa
from alembic import op

revision = "20261208_1300"
down_revision = "20261208_1200"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_teacher_lesson_annotations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False
        ),
        sa.Column(
            "lesson_file_id",
            sa.Integer(),
            sa.ForeignKey("school_private_lesson_files.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "teacher_id",
            sa.Integer(),
            sa.ForeignKey("school_teachers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("strokes_json", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "lesson_file_id",
            "teacher_id",
            name="uq_school_teacher_annotation_file_teacher",
        ),
    )
    op.create_index(
        "ix_school_teacher_lesson_annotations_structure_id",
        "school_teacher_lesson_annotations",
        ["structure_id"],
    )


def downgrade():
    op.drop_index(
        "ix_school_teacher_lesson_annotations_structure_id",
        table_name="school_teacher_lesson_annotations",
    )
    op.drop_table("school_teacher_lesson_annotations")

"""Prepared-only tenant consistency constraints for school private file metadata.

Do not execute without the documented Neon preflight and review. This migration
adds no columns and deletes no data, but it will refuse inconsistent existing rows.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261203_1300"
down_revision = "20261203_1200"
branch_labels = None
depends_on = None


def _assert_consistent_rows(connection):
    count = connection.execute(sa.text("""
        SELECT COUNT(*)
        FROM school_private_lesson_files f
        LEFT JOIN school_lessons l ON l.id = f.lesson_id AND l.structure_id = f.structure_id
        LEFT JOIN school_teachers t ON t.id = f.uploaded_by_teacher_id AND t.structure_id = f.structure_id
        WHERE l.id IS NULL OR t.id IS NULL
    """)).scalar()
    if count:
        raise RuntimeError(
            "Refusing tenant constraint migration: inconsistent private file metadata exists"
        )


def upgrade():
    connection = op.get_bind()
    _assert_consistent_rows(connection)
    with op.batch_alter_table("school_lessons") as batch:
        batch.create_unique_constraint(
            "uq_school_lessons_structure_id", ["structure_id", "id"]
        )
    with op.batch_alter_table("school_teachers") as batch:
        batch.create_unique_constraint(
            "uq_school_teachers_structure_id", ["structure_id", "id"]
        )
    with op.batch_alter_table("school_private_lesson_files") as batch:
        batch.create_index(
            "ix_private_file_structure_lesson", ["structure_id", "lesson_id"]
        )
        batch.create_index(
            "ix_private_file_structure_teacher",
            ["structure_id", "uploaded_by_teacher_id"],
        )
        batch.create_foreign_key(
            "fk_private_file_structure_lesson",
            "school_lessons",
            ["structure_id", "lesson_id"],
            ["structure_id", "id"],
        )
        batch.create_foreign_key(
            "fk_private_file_structure_teacher",
            "school_teachers",
            ["structure_id", "uploaded_by_teacher_id"],
            ["structure_id", "id"],
        )


def downgrade():
    with op.batch_alter_table("school_private_lesson_files") as batch:
        batch.drop_constraint("fk_private_file_structure_teacher", type_="foreignkey")
        batch.drop_constraint("fk_private_file_structure_lesson", type_="foreignkey")
        batch.drop_index("ix_private_file_structure_teacher")
        batch.drop_index("ix_private_file_structure_lesson")
    with op.batch_alter_table("school_teachers") as batch:
        batch.drop_constraint("uq_school_teachers_structure_id", type_="unique")
    with op.batch_alter_table("school_lessons") as batch:
        batch.drop_constraint("uq_school_lessons_structure_id", type_="unique")

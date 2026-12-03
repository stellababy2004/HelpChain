"""Allow teacher-authored lessons without impersonating an administrator."""
import sqlalchemy as sa
from alembic import op

revision = "20261203_1100"
down_revision = "20261203_1000"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("school_lessons") as batch:
        batch.alter_column("created_by_admin_id", existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column("created_by_teacher_id", sa.Integer(), nullable=True))
        batch.create_foreign_key("fk_school_lesson_teacher", "school_teachers", ["created_by_teacher_id"], ["id"])
        batch.create_check_constraint("ck_school_lesson_author_exactly_one",
                                      "(created_by_admin_id IS NOT NULL AND created_by_teacher_id IS NULL) OR (created_by_admin_id IS NULL AND created_by_teacher_id IS NOT NULL)")


def downgrade():
    connection = op.get_bind()
    count = connection.execute(sa.text("SELECT COUNT(*) FROM school_lessons WHERE created_by_teacher_id IS NOT NULL")).scalar()
    if count:
        raise RuntimeError("Cannot downgrade while teacher-authored lessons exist")
    with op.batch_alter_table("school_lessons") as batch:
        batch.drop_constraint("ck_school_lesson_author_exactly_one", type_="check")
        batch.drop_constraint("fk_school_lesson_teacher", type_="foreignkey")
        batch.drop_column("created_by_teacher_id")
        batch.alter_column("created_by_admin_id", existing_type=sa.Integer(), nullable=False)

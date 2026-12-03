"""School teacher identities and per-class grants; no access enabled."""
import sqlalchemy as sa
from alembic import op

revision = "20261203_0900"
down_revision = "20261202_1300"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table("school_teachers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.UniqueConstraint("structure_id", "email", name="uq_school_teacher_email"))
    op.create_index("ix_school_teachers_structure_id", "school_teachers", ["structure_id"])
    op.create_table("school_teacher_class_grants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False),
        sa.Column("teacher_id", sa.Integer(), sa.ForeignKey("school_teachers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("class_id", sa.Integer(), sa.ForeignKey("school_classes.id", ondelete="CASCADE"), nullable=False),
        sa.UniqueConstraint("teacher_id", "class_id", name="uq_school_teacher_class_grant"))
    op.create_index("ix_school_teacher_class_grants_structure_id", "school_teacher_class_grants", ["structure_id"])


def downgrade():
    op.drop_index("ix_school_teacher_class_grants_structure_id", table_name="school_teacher_class_grants")
    op.drop_table("school_teacher_class_grants")
    op.drop_index("ix_school_teachers_structure_id", table_name="school_teachers")
    op.drop_table("school_teachers")

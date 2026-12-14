"""Independent private school gallery; downgrade removes gallery metadata only."""

import sqlalchemy as sa
from alembic import op

revision = "20261214_1200"
down_revision = "20261211_1200"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "school_gallery_albums",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False
        ),
        sa.Column(
            "class_id", sa.Integer(), sa.ForeignKey("school_classes.id"), nullable=True
        ),
        sa.Column("created_by_admin_id", sa.Integer(), sa.ForeignKey("admin_users.id")),
        sa.Column(
            "created_by_teacher_id", sa.Integer(), sa.ForeignKey("school_teachers.id")
        ),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("length(trim(title)) > 0", name="ck_gallery_album_title"),
        sa.CheckConstraint(
            "(created_by_admin_id IS NOT NULL AND created_by_teacher_id IS NULL) OR "
            "(created_by_admin_id IS NULL AND created_by_teacher_id IS NOT NULL AND class_id IS NOT NULL)",
            name="ck_gallery_album_author",
        ),
        sa.UniqueConstraint("structure_id", "id", name="uq_gallery_album_structure_id"),
    )
    op.create_table(
        "school_gallery_photos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "structure_id", sa.Integer(), sa.ForeignKey("structures.id"), nullable=False
        ),
        sa.Column("album_id", sa.Integer(), nullable=False),
        sa.Column("deletion_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "upload_pending", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column("label", sa.String(200), nullable=False),
        sa.Column("object_key", sa.String(256), nullable=False, unique=True),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["structure_id", "album_id"],
            ["school_gallery_albums.structure_id", "school_gallery_albums.id"],
            name="fk_gallery_photo_album",
        ),
        sa.CheckConstraint(
            "content_type IN ('image/png','image/jpeg')", name="ck_gallery_photo_type"
        ),
        sa.CheckConstraint(
            "size_bytes > 0 AND size_bytes <= 10485760", name="ck_gallery_photo_size"
        ),
    )
    for table, columns in (
        ("school_gallery_albums", ("structure_id", "class_id")),
        ("school_gallery_photos", ("structure_id", "album_id")),
    ):
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade():
    op.drop_table("school_gallery_photos")
    op.drop_table("school_gallery_albums")

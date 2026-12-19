"""Verify existing school tenant constraints before enabling retention tooling.

The ORM now declares the unique targets already introduced by revisions
20261203_1300 and 20261205_1200. No schema or data changes are required.
"""

import sqlalchemy as sa
from alembic import op

revision = "20261219_1200"
down_revision = "20261216_1300"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table in ("school_classes", "school_lessons", "school_teachers"):
        targets = {
            tuple(item.get("column_names") or ())
            for item in inspector.get_unique_constraints(table)
        }
        if ("structure_id", "id") not in targets:
            raise RuntimeError(f"Missing existing tenant unique constraint: {table}")


def downgrade():
    # Verification only: preserve constraints owned by earlier revisions.
    pass

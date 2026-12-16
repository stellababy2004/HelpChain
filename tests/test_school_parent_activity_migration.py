"""Parent activity migration must not invent historical timestamps."""

import importlib

import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


def test_parent_activity_migration_upgrade_and_rollback():
    migration = importlib.import_module(
        "migrations.versions.20261216_1300_school_parent_activity"
    )
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(sa.text("CREATE TABLE parent_contacts (id INTEGER PRIMARY KEY)"))
        conn.execute(sa.text("INSERT INTO parent_contacts (id) VALUES (1)"))
        with Operations.context(MigrationContext.configure(conn)):
            migration.upgrade()
            assert conn.execute(
                sa.text(
                    "SELECT last_login_at, last_invitation_sent_at FROM parent_contacts"
                )
            ).one() == (None, None)
            migration.downgrade()
        assert [c["name"] for c in sa.inspect(conn).get_columns("parent_contacts")] == [
            "id"
        ]
        assert conn.execute(sa.text("SELECT id FROM parent_contacts")).scalar_one() == 1

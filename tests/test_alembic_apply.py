import pathlib

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from flask import Flask
from sqlalchemy import create_engine, inspect

try:
    # canonical db instance used by the app
    from backend.extensions import db as canonical_db
except Exception:
    canonical_db = None

try:
    from flask_migrate import Migrate
except Exception:
    Migrate = None


def _temp_db_url(tmp_path, filename):
    db_file = tmp_path / filename
    if db_file.exists():
        db_file.unlink()
    db_file.touch()
    return f"sqlite:///{db_file}"


def test_alembic_upgrade_on_clean_sqlite(tmp_path):
    """Integration test: apply Alembic migrations to a fresh SQLite file DB.

    This test creates a temporary SQLite database file, configures Alembic to
    use it, runs `upgrade head` and asserts that at least some expected
    tables were created. This helps catch migration ordering or runtime
    errors in CI early.
    """
    repo_root = pathlib.Path(__file__).resolve().parents[1]

    # Canonical Alembic root is repository-level migrations/
    alembic_ini = repo_root / "migrations" / "alembic.ini"
    assert alembic_ini.exists(), f"alembic.ini not found at {alembic_ini}"

    db_url = _temp_db_url(tmp_path, "alembic_test.db")

    cfg = Config(str(alembic_ini))
    # Force the SQLAlchemy url to our temporary DB
    cfg.set_main_option("sqlalchemy.url", db_url)
    # Ensure Alembic uses the canonical repository migrations folder
    cfg.set_main_option("script_location", str(repo_root / "migrations"))

    # Run the migrations. Alembic's env.py expects a Flask `current_app` with
    # the Flask-Migrate extension registered. Create a minimal app context
    # and register the canonical `db` and `Migrate` so env.py can obtain the
    # engine and metadata.
    if canonical_db is None or Migrate is None:
        raise RuntimeError(
            "Required Flask extensions (backend.extensions or flask_migrate) not importable"
        )

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    # Ensure SQLite can be used from multiple connections in tests
    app.config.setdefault(
        "SQLALCHEMY_ENGINE_OPTIONS", {"connect_args": {"check_same_thread": False}}
    )

    # Initialize extensions and Flask-Migrate
    canonical_db.init_app(app)
    migrate = Migrate(app, canonical_db)

    # Run alembic upgrade within the app context so env.py can reference current_app
    with app.app_context():
        command.upgrade(cfg, "head")

    # Verify that tables were created
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = inspector.get_table_names()

    # Expect at least these core tables to be present after applying migrations
    assert len(tables) > 0, "No tables created by Alembic migrations"
    assert "structures" in tables, f"Expected 'structures' table not found in {tables}"
    private_file_indexes = {
        index["name"] for index in inspector.get_indexes("school_private_lesson_files")
    }
    assert "ix_private_file_structure_lesson" in private_file_indexes
    assert "ix_private_file_structure_teacher" in private_file_indexes
    private_file_foreign_keys = inspector.get_foreign_keys(
        "school_private_lesson_files"
    )
    assert any(
        foreign_key["referred_table"] == "school_lessons"
        and foreign_key["constrained_columns"] == ["structure_id", "lesson_id"]
        for foreign_key in private_file_foreign_keys
    )
    assert any(
        foreign_key["referred_table"] == "school_teachers"
        and foreign_key["constrained_columns"]
        == [
            "structure_id",
            "uploaded_by_teacher_id",
        ]
        for foreign_key in private_file_foreign_keys
    )

    protected_tables = {
        "ecole_customer_sales_queue",
        "ecole_customer_sales_review_audit",
        "ecole_customer_rate_limit",
    }
    assert protected_tables <= set(tables)

    with app.app_context():
        with pytest.raises(RuntimeError, match="Quota history downgrade blocked"):
            command.downgrade(cfg, "20261219_1200")

    assert protected_tables <= set(inspect(engine).get_table_names())

    with engine.connect() as connection:
        assert (
            connection.execute(
                sa.text("SELECT version_num FROM alembic_version")
            ).scalar_one()
            == "20261223_1500"
        )

    # Independently verify the legacy reversible migration path.
    legacy_url = _temp_db_url(tmp_path, "alembic_legacy_test.db")
    legacy_app = Flask(__name__)
    legacy_app.config["SQLALCHEMY_DATABASE_URI"] = legacy_url
    canonical_db.init_app(legacy_app)
    Migrate(legacy_app, canonical_db)

    cfg.set_main_option("sqlalchemy.url", legacy_url)

    with legacy_app.app_context():
        command.upgrade(cfg, "20261219_1200")
        command.downgrade(cfg, "20261203_1200")

    engine.dispose()
    engine = create_engine(legacy_url)

    inspector = inspect(engine)
    private_file_indexes = {
        index["name"] for index in inspector.get_indexes("school_private_lesson_files")
    }
    assert "ix_private_file_structure_lesson" not in private_file_indexes
    assert "ix_private_file_structure_teacher" not in private_file_indexes
    private_file_foreign_keys = inspector.get_foreign_keys(
        "school_private_lesson_files"
    )
    assert not any(
        foreign_key["constrained_columns"] == ["structure_id", "lesson_id"]
        for foreign_key in private_file_foreign_keys
    )
    assert not any(
        foreign_key["constrained_columns"]
        == [
            "structure_id",
            "uploaded_by_teacher_id",
        ]
        for foreign_key in private_file_foreign_keys
    )


def test_enterprise_structure_migration_upgrade_and_downgrade(tmp_path):
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    alembic_ini = repo_root / "migrations" / "alembic.ini"

    db_url = _temp_db_url(tmp_path, "alembic_enterprise_structure_test.db")

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.set_main_option("script_location", str(repo_root / "migrations"))

    if canonical_db is None or Migrate is None:
        raise RuntimeError(
            "Required Flask extensions (backend.extensions or flask_migrate) not importable"
        )

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    app.config.setdefault(
        "SQLALCHEMY_ENGINE_OPTIONS", {"connect_args": {"check_same_thread": False}}
    )
    canonical_db.init_app(app)
    Migrate(app, canonical_db)

    enterprise_structure_columns = {
        "organization_type",
        "description",
        "legal_name",
        "registration_number",
        "website",
        "email",
        "phone",
        "emergency_phone",
        "opening_hours",
        "head_office",
        "departments_json",
        "territory",
        "capabilities_json",
        "languages_json",
        "priority_domains_json",
        "accepted_case_types_json",
        "required_documents_json",
        "supported_populations_json",
        "risk_level",
        "updated_at",
    }
    enterprise_service_columns = {
        "category",
        "availability",
        "capacity",
        "responsible_professionals_json",
        "opening_hours",
        "coverage",
        "updated_at",
    }

    with app.app_context():
        command.upgrade(cfg, "20260728_1500")
        engine = canonical_db.engine
        inspector = inspect(engine)
        assert "structure_contacts" in inspector.get_table_names()
        assert "structure_coverage_areas" in inspector.get_table_names()
        structure_columns = {col["name"] for col in inspector.get_columns("structures")}
        service_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        assert enterprise_structure_columns <= structure_columns
        assert enterprise_service_columns <= service_columns

        command.downgrade(cfg, "20260728_0900")
        inspector = inspect(engine)
        assert "structure_contacts" not in inspector.get_table_names()
        assert "structure_coverage_areas" not in inspector.get_table_names()
        structure_columns = {col["name"] for col in inspector.get_columns("structures")}
        service_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        assert enterprise_structure_columns.isdisjoint(structure_columns)
        assert enterprise_service_columns.isdisjoint(service_columns)


def test_enterprise_service_catalog_migration_upgrade_and_downgrade(tmp_path):
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    alembic_ini = repo_root / "migrations" / "alembic.ini"

    db_url = _temp_db_url(tmp_path, "alembic_enterprise_service_catalog_test.db")

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.set_main_option("script_location", str(repo_root / "migrations"))

    if canonical_db is None or Migrate is None:
        raise RuntimeError(
            "Required Flask extensions (backend.extensions or flask_migrate) not importable"
        )

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    app.config.setdefault(
        "SQLALCHEMY_ENGINE_OPTIONS", {"connect_args": {"check_same_thread": False}}
    )
    canonical_db.init_app(app)
    Migrate(app, canonical_db)

    service_catalog_columns = {
        "description",
        "status",
        "priority",
        "response_sla_hours",
        "target_population",
        "eligibility",
        "required_documents_json",
        "languages_json",
        "contact_name",
        "contact_email",
        "contact_phone",
        "tags_json",
        "risk_level",
        "territory",
        "referral_required",
        "emergency_support",
    }

    with app.app_context():
        command.upgrade(cfg, "20260728_1800")
        engine = canonical_db.engine
        inspector = inspect(engine)
        service_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        assert service_catalog_columns <= service_columns

        command.downgrade(cfg, "20260728_1500")
        inspector = inspect(engine)
        service_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        assert service_catalog_columns.isdisjoint(service_columns)


def test_enterprise_workspace_phase5_migration_upgrade_and_downgrade(tmp_path):
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    alembic_ini = repo_root / "migrations" / "alembic.ini"

    db_url = _temp_db_url(tmp_path, "alembic_enterprise_workspace_phase5_test.db")

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.set_main_option("script_location", str(repo_root / "migrations"))

    if canonical_db is None or Migrate is None:
        raise RuntimeError(
            "Required Flask extensions (backend.extensions or flask_migrate) not importable"
        )

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    app.config.setdefault(
        "SQLALCHEMY_ENGINE_OPTIONS", {"connect_args": {"check_same_thread": False}}
    )
    canonical_db.init_app(app)
    Migrate(app, canonical_db)

    contact_columns = {"preferred_communication"}
    service_columns_expected = {"notes"}
    coverage_columns = {
        "region",
        "administrative_code",
        "geometry_kind",
        "geometry_data_json",
    }

    with app.app_context():
        command.upgrade(cfg, "20260729_1200")
        engine = canonical_db.engine
        inspector = inspect(engine)

        actual_contact_columns = {
            col["name"] for col in inspector.get_columns("structure_contacts")
        }
        actual_service_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        actual_coverage_columns = {
            col["name"] for col in inspector.get_columns("structure_coverage_areas")
        }
        assert contact_columns <= actual_contact_columns
        assert service_columns_expected <= actual_service_columns
        assert coverage_columns <= actual_coverage_columns


def test_service_workspace_migration_upgrade_and_downgrade(tmp_path):
    repo_root = pathlib.Path(__file__).resolve().parents[1]
    alembic_ini = repo_root / "migrations" / "alembic.ini"

    db_url = _temp_db_url(tmp_path, "alembic_service_workspace_test.db")

    cfg = Config(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", db_url)
    cfg.set_main_option("script_location", str(repo_root / "migrations"))

    if canonical_db is None or Migrate is None:
        raise RuntimeError(
            "Required Flask extensions (backend.extensions or flask_migrate) not importable"
        )

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = db_url
    app.config.setdefault(
        "SQLALCHEMY_ENGINE_OPTIONS", {"connect_args": {"check_same_thread": False}}
    )
    canonical_db.init_app(app)
    Migrate(app, canonical_db)

    expected_columns = {
        "available_capacity_override",
        "waiting_time_minutes",
        "routing_rules_json",
    }

    with app.app_context():
        command.upgrade(cfg, "20260729_1600")
        engine = canonical_db.engine
        inspector = inspect(engine)
        actual_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        assert expected_columns <= actual_columns

        command.downgrade(cfg, "20260729_1200")
        inspector = inspect(engine)
        actual_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        assert expected_columns.isdisjoint(actual_columns)

        command.upgrade(cfg, "20260729_1600")
        inspector = inspect(engine)
        actual_columns = {
            col["name"] for col in inspector.get_columns("structure_services")
        }
        assert expected_columns <= actual_columns

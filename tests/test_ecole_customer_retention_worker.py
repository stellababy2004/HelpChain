import pytest

from datetime import datetime, timezone, timedelta
from sqlalchemy import create_engine, select, func

from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    metadata,
    queue,
    review_audit,
)
from backend.helpchain_backend.src.services.ecole_sales.customer_retention import (
    run_retention,
)


@pytest.fixture
def retention_engine(monkeypatch):
    monkeypatch.delenv("HC_ECOLE_CUSTOMER_RETENTION_ENABLED", raising=False)
    monkeypatch.delenv("HC_ECOLE_CUSTOMER_RETENTION_APPROVED", raising=False)

    engine = create_engine("sqlite:///:memory:")
    metadata.create_all(engine)
    now = datetime.now(timezone.utc)

    with engine.begin() as conn:
        for i, status in enumerate(
            ["REVIEW_REQUIRED", "APPROVED", "REJECTED", "REVIEW_REQUIRED"]
        ):
            rid = f"{i:032x}"

            conn.execute(
                queue.insert().values(
                    request_id=rid,
                    digest=f"{i:064x}",
                    payload="SYNTHETIC",
                    status=status,
                    created_at=now - timedelta(days=31),
                    retention_until=now + timedelta(days=-1 if i < 3 else 1),
                )
            )

            if i in (1, 2):
                conn.execute(
                    review_audit.insert().values(
                        event_id=f"{i:032x}",
                        request_id=rid,
                        actor_id=1,
                        decision=status,
                        created_at=now,
                    )
                )

    try:
        yield engine
    finally:
        engine.dispose()


def count(engine, table):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(table)).scalar_one()


def test_retention_dry_run(retention_engine):
    assert run_retention(retention_engine) == {
        "mode": "dry-run",
        "expired": 3,
        "deleted": 0,
    }
    assert count(retention_engine, queue) == 4


@pytest.mark.parametrize(
    "flag",
    [
        None,
        "HC_ECOLE_CUSTOMER_RETENTION_ENABLED",
        "HC_ECOLE_CUSTOMER_RETENTION_APPROVED",
    ],
)
def test_retention_requires_both_flags(retention_engine, monkeypatch, flag):
    if flag:
        monkeypatch.setenv(flag, "true")

    with pytest.raises(ValueError):
        run_retention(retention_engine, execute=True)

    assert count(retention_engine, queue) == 4


def test_retention_execute(retention_engine, monkeypatch):
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_RETENTION_ENABLED", "true")
    monkeypatch.setenv("HC_ECOLE_CUSTOMER_RETENTION_APPROVED", "true")

    assert run_retention(retention_engine, execute=True)["deleted"] == 3

    assert count(retention_engine, queue) == 1
    assert count(retention_engine, review_audit) == 0

    assert run_retention(retention_engine, execute=True)["deleted"] == 0

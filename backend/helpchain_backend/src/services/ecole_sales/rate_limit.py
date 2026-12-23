"""Atomic fixed-window quota for synthetic Ecole intake."""

from sqlalchemy import (
    Column, MetaData, String, Integer, Table, text
)

metadata = MetaData()

quota = Table(
    "ecole_synthetic_rate_limit",
    metadata,
    Column("bucket", String(100), primary_key=True),
    Column("window_id", Integer, primary_key=True),
    Column("hits", Integer, nullable=False),
)


def consume(engine, bucket, window_id, limit):
    if engine.dialect.name not in ("sqlite", "postgresql"):
        raise ValueError("UNSUPPORTED_DATABASE")

    if limit <= 0 or window_id < 0:
        raise ValueError("INVALID_QUOTA")

    statement = text("""
        INSERT INTO ecole_synthetic_rate_limit
            (bucket, window_id, hits)
        VALUES (:bucket, :window_id, 1)
        ON CONFLICT (bucket, window_id)
        DO UPDATE SET hits =
            ecole_synthetic_rate_limit.hits + 1
        WHERE ecole_synthetic_rate_limit.hits < :limit
        RETURNING hits
    """)

    with engine.begin() as conn:
        result = conn.execute(statement, {
            "bucket": bucket,
            "window_id": window_id,
            "limit": limit,
        }).scalar_one_or_none()

    return result is not None

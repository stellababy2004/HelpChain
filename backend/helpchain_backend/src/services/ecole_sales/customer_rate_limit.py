"""Atomic fixed-window quota for customer Ecole intake."""

from sqlalchemy import Column, Integer, MetaData, String, Table, text

metadata = MetaData()

quota = Table(
    "ecole_customer_rate_limit",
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
        INSERT INTO ecole_customer_rate_limit
            (bucket, window_id, hits)
        VALUES (:bucket, :window_id, 1)
        ON CONFLICT (bucket, window_id)
        DO UPDATE SET hits =
            ecole_customer_rate_limit.hits + 1
        WHERE ecole_customer_rate_limit.hits < :limit
        RETURNING hits
    """)

    with engine.begin() as conn:
        result = conn.execute(
            statement,
            {
                "bucket": bucket,
                "window_id": window_id,
                "limit": limit,
            },
        ).scalar_one_or_none()

    return result is not None


class QuotaExceeded(Exception):
    """Rollback the complete quota transaction."""


def consume_request(engine, ip, secret, now=None):
    import hashlib
    import hmac
    import time

    if engine.dialect.name not in ("sqlite", "postgresql"):
        raise ValueError("UNSUPPORTED_DATABASE")

    if not isinstance(secret, bytes) or len(secret) < 32:
        raise ValueError("INVALID_QUOTA_SECRET")

    import ipaddress

    if not isinstance(ip, str) or not ip or "%" in ip:
        raise ValueError("INVALID_CLIENT_IP")

    address = ipaddress.ip_address(ip)

    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped

    ip = address.compressed

    now = int(time.time()) if now is None else int(now)

    if now < 0:
        raise ValueError("INVALID_TIME")

    minute = now // 60
    day = now // 86400

    identity = hmac.new(secret, ip.encode("utf-8"), hashlib.sha256).hexdigest()

    statement = text("""
        INSERT INTO ecole_customer_rate_limit
            (bucket, window_id, hits)
        VALUES (:bucket, :window_id, 1)
        ON CONFLICT (bucket, window_id)
        DO UPDATE SET hits =
            ecole_customer_rate_limit.hits + 1
        WHERE ecole_customer_rate_limit.hits < :limit
        RETURNING hits
    """)

    try:
        with engine.begin() as conn:
            for bucket, window, limit in (
                ("global", day, 100),
                ("ip:" + identity, minute, 5),
            ):
                result = conn.execute(
                    statement,
                    {
                        "bucket": bucket,
                        "window_id": window,
                        "limit": limit,
                    },
                ).scalar_one_or_none()

                if result is None:
                    raise QuotaExceeded()

            conn.execute(
                text("""
                DELETE FROM ecole_customer_rate_limit
                WHERE
                    (bucket = 'global'
                     AND window_id < :old_day)
                    OR
                    (bucket LIKE 'ip:%'
                     AND window_id < :old_minute)
            """),
                {
                    "old_day": day - 1,
                    "old_minute": minute - 1440,
                },
            )

    except QuotaExceeded:
        return False

    return True

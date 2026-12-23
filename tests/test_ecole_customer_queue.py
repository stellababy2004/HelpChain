import base64
import json
import secrets
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, func, select

from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    enqueue as raw_enqueue,
)
from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    metadata,
    queue,
)

ENCRYPTION_KEY = Fernet.generate_key()
DIGEST_KEY = secrets.token_bytes(32)


def enqueue(engine, data, *, enabled=False):
    return raw_enqueue(
        engine,
        data,
        enabled=enabled,
        encryption_key=ENCRYPTION_KEY,
        digest_key=DIGEST_KEY,
    )


@pytest.fixture
def engine(tmp_path):
    e = create_engine(
        "sqlite:///" + str(tmp_path / "customer-test.db"),
        hide_parameters=True,
        connect_args={"timeout": 30},
    )
    metadata.create_all(e)
    try:
        yield e
    finally:
        e.dispose()


def payload():
    return {
        "email": "director@example.invalid",
        "organization": "SYNTHETIC SCHOOL",
        "language": "fr",
        "contact_requested": True,
        "qualification": {
            "role": "director",
            "classes": "1-3",
            "start": "one_month",
            "budget": "to_discuss",
            "organisation_type": "school_france",
        },
    }


def count(engine):
    with engine.connect() as conn:
        return conn.execute(select(func.count()).select_from(queue)).scalar_one()


def test_disabled(engine):
    with pytest.raises(ValueError, match="CUSTOMER_QUEUE_DISABLED"):
        enqueue(engine, payload())
    assert count(engine) == 0


def test_review_only(engine):
    result = enqueue(engine, payload(), enabled=True)
    assert result["created"] is True
    assert result["human_review_required"] is True
    assert result["send_authorized"] is False
    assert result["crm_write_authorized"] is False

    with engine.connect() as conn:
        row = conn.execute(select(queue)).mappings().one()

    assert row["status"] == "REVIEW_REQUIRED"
    assert row["request_id"] == result["request_id"]
    assert (
        json.loads(Fernet(ENCRYPTION_KEY).decrypt(row["payload"].encode("ascii")))[
            "assessment"
        ]["offer"]["indicative_annual_eur"]
        == 1200
    )
    assert (row["retention_until"] - row["created_at"]).days == 30


def test_duplicate(engine):
    first = enqueue(engine, payload(), enabled=True)
    second = enqueue(engine, payload(), enabled=True)
    assert second["created"] is False
    assert first["request_id"] == second["request_id"]
    assert count(engine) == 1


def test_normalized_duplicate(engine):
    first = enqueue(engine, payload(), enabled=True)
    data = payload()
    data["email"] = " DIRECTOR@EXAMPLE.INVALID "
    second = enqueue(engine, data, enabled=True)
    assert first["request_id"] == second["request_id"]
    assert count(engine) == 1


def test_invalid_no_write(engine):
    data = payload()
    data["contact_requested"] = False
    with pytest.raises(ValueError):
        enqueue(engine, data, enabled=True)
    assert count(engine) == 0


def test_concurrent_duplicate(engine):
    def submit(_):
        return enqueue(engine, payload(), enabled=True)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(16)))

    assert sum(r["created"] for r in results) == 1
    assert len({r["request_id"] for r in results}) == 1
    assert count(engine) == 1


def test_distinct_requests(engine):
    first = enqueue(engine, payload(), enabled=True)
    data = payload()
    data["email"] = "second@example.invalid"
    second = enqueue(engine, data, enabled=True)
    assert first["request_id"] != second["request_id"]
    assert count(engine) == 2


def test_missing_keys_no_write(engine):
    with pytest.raises(ValueError):
        raw_enqueue(engine, payload(), enabled=True)
    assert count(engine) == 0


def test_invalid_encryption_key(engine):
    with pytest.raises(ValueError):
        raw_enqueue(
            engine,
            payload(),
            enabled=True,
            encryption_key=b"invalid",
            digest_key=DIGEST_KEY,
        )
    assert count(engine) == 0


def test_invalid_digest_key(engine):
    with pytest.raises(ValueError):
        raw_enqueue(
            engine,
            payload(),
            enabled=True,
            encryption_key=ENCRYPTION_KEY,
            digest_key=b"short",
        )
    assert count(engine) == 0


def test_key_reuse_forbidden(engine):
    with pytest.raises(ValueError, match="KEY_REUSE_FORBIDDEN"):
        raw_enqueue(
            engine,
            payload(),
            enabled=True,
            encryption_key=ENCRYPTION_KEY,
            digest_key=base64.urlsafe_b64decode(ENCRYPTION_KEY),
        )
    assert count(engine) == 0


def test_payload_not_plaintext(engine):
    enqueue(engine, payload(), enabled=True)

    with engine.connect() as conn:
        row = conn.execute(select(queue)).mappings().one()

    assert "director@example.invalid" not in row["payload"]
    assert "SYNTHETIC SCHOOL" not in row["payload"]

    decoded = Fernet(ENCRYPTION_KEY).decrypt(row["payload"].encode("ascii"))
    assert json.loads(decoded)["request"]["email"] == ("director@example.invalid")


def test_wrong_key_cannot_read(engine):
    enqueue(engine, payload(), enabled=True)

    with engine.connect() as conn:
        stored = conn.execute(select(queue.c.payload)).scalar_one()

    with pytest.raises(InvalidToken):
        Fernet(Fernet.generate_key()).decrypt(stored.encode("ascii"))


from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import update

from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    purge_expired,
)


def set_expiry(engine, request_id, expiry):
    with engine.begin() as conn:
        conn.execute(
            update(queue)
            .where(queue.c.request_id == request_id)
            .values(retention_until=expiry)
        )


def test_purge_disabled(engine):
    enqueue(engine, payload(), enabled=True)
    with pytest.raises(ValueError, match="CUSTOMER_PURGE_DISABLED"):
        purge_expired(engine)
    assert count(engine) == 1


def test_purge_expired_only(engine):
    now = datetime.now(UTC)

    expired = enqueue(engine, payload(), enabled=True)
    set_expiry(
        engine,
        expired["request_id"],
        now - timedelta(seconds=1),
    )

    data = payload()
    data["email"] = "active@example.invalid"
    active = enqueue(engine, data, enabled=True)

    result = purge_expired(engine, enabled=True, now=now)
    assert result["deleted"] == 1

    with engine.connect() as conn:
        remaining = conn.execute(select(queue.c.request_id)).scalar_one()

    assert remaining == active["request_id"]


def test_purge_exact_boundary(engine):
    now = datetime.now(UTC)
    result = enqueue(engine, payload(), enabled=True)
    set_expiry(engine, result["request_id"], now)

    assert purge_expired(engine, enabled=True, now=now)["deleted"] == 1

    assert count(engine) == 0


def test_purge_invalid_time_no_write(engine):
    enqueue(engine, payload(), enabled=True)

    with pytest.raises(ValueError, match="INVALID_RETENTION_TIME"):
        purge_expired(
            engine,
            enabled=True,
            now=datetime(2026, 12, 23),
        )

    assert count(engine) == 1


def test_purge_repeat_safe(engine):
    now = datetime.now(UTC)
    result = enqueue(engine, payload(), enabled=True)
    set_expiry(
        engine,
        result["request_id"],
        now - timedelta(days=1),
    )

    assert purge_expired(engine, enabled=True, now=now)["deleted"] == 1

    assert purge_expired(engine, enabled=True, now=now)["deleted"] == 0

    assert count(engine) == 0


from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import event, func

from backend.helpchain_backend.src.services.ecole_sales.customer_queue import (
    review_audit,
    review_request,
)


def review_state(engine, request_id):
    with engine.connect() as conn:
        status = conn.execute(
            select(queue.c.status).where(queue.c.request_id == request_id)
        ).scalar_one()
        audits = conn.execute(
            select(func.count()).select_from(review_audit)
        ).scalar_one()
    return status, audits


def test_review_approved(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    result = review_request(engine, rid, "APPROVED", 1, enabled=True)
    assert result["status"] == "APPROVED"
    assert result["send_authorized"] is False
    assert result["crm_write_authorized"] is False
    assert review_state(engine, rid) == ("APPROVED", 1)

    with engine.connect() as conn:
        audit = conn.execute(select(review_audit)).mappings().one()
    assert audit["actor_id"] == 1
    assert audit["request_id"] == rid
    assert audit["decision"] == "APPROVED"


def test_review_rejected(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    review_request(engine, rid, "REJECTED", 1, enabled=True)
    assert review_state(engine, rid) == ("REJECTED", 1)


def test_review_disabled(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    with pytest.raises(ValueError, match="CUSTOMER_REVIEW_DISABLED"):
        review_request(engine, rid, "APPROVED", 1)
    assert review_state(engine, rid) == ("REVIEW_REQUIRED", 0)


def test_review_invalid_actor(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    with pytest.raises(ValueError, match="INVALID_ACTOR"):
        review_request(engine, rid, "APPROVED", 0, enabled=True)
    assert review_state(engine, rid) == ("REVIEW_REQUIRED", 0)


def test_review_invalid_decision(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    with pytest.raises(ValueError, match="INVALID_DECISION"):
        review_request(engine, rid, "SEND", 1, enabled=True)
    assert review_state(engine, rid) == ("REVIEW_REQUIRED", 0)


def test_review_expired(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    set_expiry(engine, rid, datetime.now(UTC) - timedelta(days=1))
    with pytest.raises(ValueError, match="REQUEST_NOT_REVIEWABLE"):
        review_request(engine, rid, "APPROVED", 1, enabled=True)
    assert review_state(engine, rid) == ("REVIEW_REQUIRED", 0)


def test_review_cannot_reverse_decision(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    review_request(engine, rid, "APPROVED", 1, enabled=True)
    with pytest.raises(ValueError, match="REQUEST_NOT_REVIEWABLE"):
        review_request(engine, rid, "REJECTED", 1, enabled=True)
    assert review_state(engine, rid) == ("APPROVED", 1)


def test_review_concurrent(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]

    def attempt(decision):
        try:
            review_request(engine, rid, decision, 1, enabled=True)
            return decision
        except ValueError as exc:
            assert str(exc) == "REQUEST_NOT_REVIEWABLE"
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, ["APPROVED", "REJECTED"] * 8))

    winners = [value for value in results if value is not None]
    assert len(winners) == 1
    assert review_state(engine, rid) == (winners[0], 1)


def test_review_audit_failure_rolls_back(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]

    def fail_audit(conn, cursor, statement, parameters, context, executemany):
        if (
            "INSERT INTO" in statement.upper()
            and review_audit.name in statement.lower()
        ):
            raise RuntimeError("SYNTHETIC_AUDIT_FAILURE")

    event.listen(engine, "before_cursor_execute", fail_audit)

    try:
        with pytest.raises(RuntimeError, match="SYNTHETIC_AUDIT_FAILURE"):
            review_request(engine, rid, "APPROVED", 1, enabled=True)
    finally:
        event.remove(engine, "before_cursor_execute", fail_audit)

    assert review_state(engine, rid) == ("REVIEW_REQUIRED", 0)


def test_purge_removes_review_audit(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    review_request(engine, rid, "APPROVED", 1, enabled=True)
    now = datetime.now(UTC)
    set_expiry(engine, rid, now - timedelta(days=1))

    assert purge_expired(engine, enabled=True, now=now)["deleted"] == 1

    with engine.connect() as conn:
        assert conn.execute(select(func.count()).select_from(queue)).scalar_one() == 0
        assert (
            conn.execute(select(func.count()).select_from(review_audit)).scalar_one()
            == 0
        )


def test_purge_preserves_active_review(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    review_request(engine, rid, "APPROVED", 1, enabled=True)

    assert purge_expired(engine, enabled=True)["deleted"] == 0
    assert review_state(engine, rid) == ("APPROVED", 1)


def test_purge_rejected_review(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    review_request(engine, rid, "REJECTED", 1, enabled=True)
    now = datetime.now(UTC)
    set_expiry(engine, rid, now)

    assert purge_expired(engine, enabled=True, now=now)["deleted"] == 1

    with engine.connect() as conn:
        assert (
            conn.execute(select(func.count()).select_from(review_audit)).scalar_one()
            == 0
        )


def test_purge_audit_failure_rolls_back(engine):
    rid = enqueue(engine, payload(), enabled=True)["request_id"]
    review_request(engine, rid, "APPROVED", 1, enabled=True)
    now = datetime.now(UTC)
    set_expiry(engine, rid, now - timedelta(days=1))

    def fail_delete(conn, cursor, statement, parameters, context, executemany):
        if (
            "DELETE FROM" in statement.upper()
            and review_audit.name in statement.lower()
        ):
            raise RuntimeError("SYNTHETIC_PURGE_FAILURE")

    event.listen(engine, "before_cursor_execute", fail_delete)

    try:
        with pytest.raises(RuntimeError, match="SYNTHETIC_PURGE_FAILURE"):
            purge_expired(engine, enabled=True, now=now)
    finally:
        event.remove(engine, "before_cursor_execute", fail_delete)

    assert review_state(engine, rid) == ("APPROVED", 1)


def test_purge_preserves_unrelated_audit(engine):
    first = payload()
    second = payload()
    second["email"] = "second@example.invalid"

    expired = enqueue(engine, first, enabled=True)["request_id"]
    active = enqueue(engine, second, enabled=True)["request_id"]

    review_request(engine, expired, "APPROVED", 1, enabled=True)
    review_request(engine, active, "REJECTED", 1, enabled=True)

    now = datetime.now(UTC)
    set_expiry(engine, expired, now - timedelta(days=1))

    assert purge_expired(engine, enabled=True, now=now)["deleted"] == 1

    assert review_state(engine, active) == ("REJECTED", 1)

    with engine.connect() as conn:
        assert conn.execute(select(review_audit.c.request_id)).scalar_one() == active


def test_concurrent_purge_and_review(engine):
    from threading import Barrier

    for index in range(10):
        data = payload()
        data["email"] = f"race-{index}@example.invalid"

        rid = enqueue(engine, data, enabled=True)["request_id"]

        cutoff = datetime.now(UTC) + timedelta(days=31)
        barrier = Barrier(2, timeout=10)

        def approve(barrier=barrier, rid=rid):
            barrier.wait()
            try:
                review_request(engine, rid, "APPROVED", 1, enabled=True)
                return "APPROVED"
            except ValueError as exc:
                assert str(exc) == "REQUEST_NOT_REVIEWABLE"
                return "NOT_REVIEWABLE"

        def purge(barrier=barrier, cutoff=cutoff):
            barrier.wait()
            return purge_expired(engine, enabled=True, now=cutoff)["deleted"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            approval = pool.submit(approve)
            deletion = pool.submit(purge)

            assert approval.result(timeout=40) in ("APPROVED", "NOT_REVIEWABLE")
            assert deletion.result(timeout=40) == 1

        with engine.connect() as conn:
            assert (
                conn.execute(
                    select(func.count())
                    .select_from(queue)
                    .where(queue.c.request_id == rid)
                ).scalar_one()
                == 0
            )

            assert (
                conn.execute(
                    select(func.count())
                    .select_from(review_audit)
                    .where(review_audit.c.request_id == rid)
                ).scalar_one()
                == 0
            )


def test_expired_duplicate_no_receipt(engine):
    from datetime import UTC

    from sqlalchemy.exc import IntegrityError

    first = enqueue(engine, payload(), enabled=True)
    set_expiry(
        engine,
        first["request_id"],
        datetime.now(UTC) - timedelta(days=1),
    )

    with engine.connect() as conn:
        before = dict(conn.execute(select(queue)).mappings().one())

    with pytest.raises(IntegrityError):
        enqueue(engine, payload(), enabled=True)

    with engine.connect() as conn:
        after = dict(conn.execute(select(queue)).mappings().one())

    assert before == after
    assert count(engine) == 1

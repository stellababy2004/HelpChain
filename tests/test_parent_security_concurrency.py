"""Concurrent redemption of one parent magic link by independent clients."""

import hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from backend.models import Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import (
    ParentAccessToken,
    ParentContact,
)


def test_concurrent_magic_link_only_one_success(app, session):
    school = Structure(name="Concurrent school", slug="parent-concurrent-school")
    session.add(school)
    session.flush()
    parent = ParentContact(structure_id=school.id, email="concurrent@test.local")
    session.add(parent)
    session.flush()
    raw = "synthetic-concurrent-token-123456"
    session.add(
        ParentAccessToken(
            parent_contact_id=parent.id,
            structure_id=school.id,
            token_hash=hashlib.sha256(raw.encode()).hexdigest(),
            expires_at=utc_now() + timedelta(hours=1),
        )
    )
    session.commit()
    # Capture scalar before workers: ORM attributes are not safe across sessions/threads.
    parent_id = parent.id
    gate = Barrier(2)

    def redeem():
        with app.test_client() as client:
            gate.wait(timeout=10)
            response = client.get(f"/parents/access/{raw}")
            with client.session_transaction() as state:
                authenticated = state.get("parent_contact_id") == parent_id
            return response.status_code, authenticated

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(redeem) for _ in range(2)]
        results = [future.result(timeout=30) for future in futures]

    assert sorted(status for status, _ in results) == [303, 400], results
    assert sum(authenticated for _, authenticated in results) == 1, results

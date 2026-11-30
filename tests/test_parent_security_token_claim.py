"""Single-use magic link must be claimable only once across independent clients."""
import hashlib
from datetime import timedelta

from backend.models import Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import ParentAccessToken, ParentContact


def test_independent_clients_cannot_redeem_same_magic_link_twice(app, session):
    school = Structure(name="Token school", slug="token-claim-school")
    session.add(school)
    session.flush()
    parent = ParentContact(structure_id=school.id, email="token-parent@test.local")
    session.add(parent)
    session.flush()
    raw = "single-use-independent-client-synthetic-token"
    token = ParentAccessToken(
        parent_contact_id=parent.id, structure_id=school.id,
        token_hash=hashlib.sha256(raw.encode()).hexdigest(),
        expires_at=utc_now() + timedelta(hours=1),
    )
    session.add(token)
    session.commit()
    first = app.test_client()
    second = app.test_client()
    first_response = first.get(f"/parents/access/{raw}")
    second_response = second.get(f"/parents/access/{raw}")
    assert first_response.status_code == 303
    assert second_response.status_code == 400
    with first.session_transaction() as state:
        assert state.get("parent_contact_id") == parent.id
    with second.session_transaction() as state:
        assert state.get("parent_contact_id") is None

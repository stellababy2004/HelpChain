"""Security event route must never persist a magic-link secret."""
import hashlib
import logging
from datetime import timedelta

from backend.models import Structure, SecurityEvent, utc_now
from backend.helpchain_backend.src.models.parent_communication import ParentContact, ParentAccessToken


def test_magic_link_secret_absent_from_security_event_route_and_logs(client, session, caplog):
    structure = Structure(name="Log test school", slug="parent-log-test")
    session.add(structure)
    session.flush()
    email = "sensitive-parent@test.local"
    parent = ParentContact(structure_id=structure.id, email=email)
    session.add(parent)
    session.flush()
    raw = "unique-synthetic-magic-secret-987654"
    session.add(ParentAccessToken(parent_contact_id=parent.id, structure_id=structure.id,
                                  token_hash=hashlib.sha256(raw.encode()).hexdigest(),
                                  expires_at=utc_now() - timedelta(minutes=1)))
    session.commit()
    with caplog.at_level(logging.INFO):
        response = client.get(f"/parents/access/{raw}")
    assert response.status_code == 400
    combined = "\n".join(record.getMessage() for record in caplog.records)
    assert raw not in combined
    assert email not in combined
    events = session.query(SecurityEvent).filter_by(event_type="parent_magic_link_rejected").all()
    assert events, "Expected security event for rejected token"
    for event in events:
        assert raw not in str(event.route)
        assert email not in str(event.route)
        assert event.route == "/parents/access/<token>"

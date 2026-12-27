import hashlib
import logging
import re
import secrets
from datetime import timedelta

from flask import Flask
from backend.models import Structure, SecurityEvent, utc_now
from backend.helpchain_backend.src.models.parent_communication import (
    ParentContact,
    ParentAccessToken,
)
from backend.helpchain_backend.src.routes.parent_portal import (
    _parent_link_correlation,
)


def test_correlation_identity():
    app = Flask(__name__)
    app.secret_key = secrets.token_bytes(32)

    a = hashlib.sha256(b"synthetic-a").hexdigest()
    b = hashlib.sha256(b"synthetic-b").hexdigest()

    with app.app_context():
        first = _parent_link_correlation(a)
        assert re.fullmatch(r"[A-F0-9]{64}", first)
        assert first == _parent_link_correlation(a)
        assert first != _parent_link_correlation(b)
        assert first.lower() != a

        app.secret_key = secrets.token_bytes(32)
        assert first != _parent_link_correlation(a)

        app.secret_key = None
        assert _parent_link_correlation(a) is None


def test_magic_link_correlation_and_privacy(client, session, caplog):
    school = Structure(
        name="Synthetic SOC school",
        slug="synthetic-soc-correlation",
    )
    session.add(school)
    session.flush()

    email = "synthetic-soc@example.invalid"
    parent = ParentContact(structure_id=school.id, email=email)
    session.add(parent)
    session.flush()

    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode()).hexdigest()

    session.add(
        ParentAccessToken(
            parent_contact_id=parent.id,
            structure_id=school.id,
            token_hash=digest,
            expires_at=utc_now() + timedelta(minutes=10),
        )
    )
    session.commit()

    with caplog.at_level(logging.INFO):
        assert client.get(f"/parents/access/{raw}").status_code == 303
        assert client.get(f"/parents/access/{raw}").status_code == 400

    with client.application.app_context():
        expected = _parent_link_correlation(digest)

    assert expected is not None

    events = (
        session.query(SecurityEvent)
        .filter(
            SecurityEvent.event_type.in_(
                [
                    "parent_magic_link_consumed",
                    "parent_magic_link_rejected",
                ]
            )
        )
        .all()
    )

    matched = [
        e for e in events if (e.meta or {}).get("link_correlation_id") == expected
    ]

    assert {e.meta["reason"] for e in matched} == {"success", "already_used"}

    combined = "\n".join(r.getMessage() for r in caplog.records)

    for value in (raw, digest, email):
        assert value not in combined
        assert all(value not in str(e.meta) for e in matched)

    assert all(e.route == "/parents/access/<token>" for e in matched)

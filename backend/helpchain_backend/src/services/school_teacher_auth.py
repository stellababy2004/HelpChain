"""Teacher login token primitives. No public login route or email delivery enabled."""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import update
from backend.extensions import db
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher, SchoolTeacherAccessToken


def utc_now():
    return datetime.now(timezone.utc)


def as_utc(value):
    return value.replace(tzinfo=timezone.utc) if value is not None and value.tzinfo is None else value


def issue_teacher_token(*, structure_id: int, teacher_id: int) -> str | None:
    """Issue only for an explicitly active teacher within the same school."""
    teacher = SchoolTeacher.query.filter_by(
        id=teacher_id, structure_id=structure_id, is_active=True
    ).first()
    if teacher is None:
        return None
    now = utc_now()
    SchoolTeacherAccessToken.query.filter_by(
        teacher_id=teacher_id, structure_id=structure_id, used_at=None
    ).update({"used_at": now}, synchronize_session=False)
    raw = secrets.token_urlsafe(32)
    db.session.add(SchoolTeacherAccessToken(
        structure_id=structure_id, teacher_id=teacher_id,
        token_hash=hashlib.sha256(raw.encode()).hexdigest(),
        expires_at=now + timedelta(minutes=15),
    ))
    db.session.commit()
    return raw


def consume_teacher_token(raw: str) -> SchoolTeacher | None:
    """Atomically consume token once; never authenticate an inactive teacher."""
    if not isinstance(raw, str) or not 32 <= len(raw) <= 256:
        return None
    digest = hashlib.sha256(raw.encode()).hexdigest()
    now = utc_now()
    token = SchoolTeacherAccessToken.query.filter_by(token_hash=digest).first()
    if token is None or token.used_at is not None or as_utc(token.expires_at) <= now:
        return None
    teacher = SchoolTeacher.query.filter_by(
        id=token.teacher_id, structure_id=token.structure_id, is_active=True
    ).first()
    if teacher is None:
        return None
    claimed = db.session.execute(
        update(SchoolTeacherAccessToken)
        .where(SchoolTeacherAccessToken.id == token.id,
               SchoolTeacherAccessToken.used_at.is_(None),
               SchoolTeacherAccessToken.expires_at > now)
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    ).rowcount == 1
    if not claimed:
        db.session.rollback()
        return None
    # A revoked token also has used_at; only successful consumption counts.
    teacher.last_login_at = now
    db.session.commit()
    return teacher

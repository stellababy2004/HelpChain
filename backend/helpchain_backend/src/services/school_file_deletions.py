"""Retryable cleanup of orphaned private lesson objects.

Run explicitly with Flask CLI; no production scheduler is enabled by this module.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from backend.extensions import db

from ..models.school_file_deletion import SchoolFileDeletion
from .school_object_storage import delete_private

logger = logging.getLogger(__name__)


def process_school_file_deletions(limit=25, *, structure_id=None, lesson_id=None):
    """Process a bounded queue batch, optionally limited to one school lesson."""
    now = datetime.now(UTC)
    query = SchoolFileDeletion.query.filter(
        SchoolFileDeletion.status.in_(("pending", "retry", "processing")),
        SchoolFileDeletion.next_attempt_at <= now,
    )
    if structure_id is not None:
        query = query.filter(SchoolFileDeletion.structure_id == structure_id)
    if lesson_id is not None:
        if structure_id is None:
            raise ValueError("Lesson cleanup requires a structure_id")
        query = query.filter(SchoolFileDeletion.lesson_id == lesson_id)
    candidates = (
        query.order_by(SchoolFileDeletion.id).limit(min(max(int(limit), 1), 100)).all()
    )
    stats = {"scanned": 0, "deleted": 0, "retried": 0}
    for item in candidates:
        # Atomic claim; concurrent workers must not process the same object.
        claimed = db.session.execute(
            update(SchoolFileDeletion)
            .where(
                SchoolFileDeletion.id == item.id,
                SchoolFileDeletion.status.in_(("pending", "retry", "processing")),
                SchoolFileDeletion.next_attempt_at <= now,
            )
            .values(
                status="processing",
                attempts=SchoolFileDeletion.attempts + 1,
                next_attempt_at=now + timedelta(minutes=20),
            )
            .execution_options(synchronize_session=False)
        )
        db.session.commit()
        if claimed.rowcount != 1:
            continue
        stats["scanned"] += 1
        try:
            delete_private(
                structure_id=item.structure_id,
                lesson_id=item.lesson_id,
                key=item.object_key,
            )
        except Exception:
            logger.warning("School object cleanup retry scheduled | job_id=%s", item.id)
            item.status = "retry"
            item.next_attempt_at = datetime.now(UTC) + timedelta(
                minutes=min(5 * (3 ** min(item.attempts - 1, 5)), 720)
            )
            stats["retried"] += 1
        else:
            item.status = "done"
            stats["deleted"] += 1
        db.session.commit()
    return stats

"""Teacher authentication links must not count suppressed emails as delivered."""
from unittest.mock import patch
from backend.mail_service import send_notification_email

TEMPLATE = "emails/school_teacher_magic_link.html"
CONTEXT = {"teacher_name": "Test", "teacher_link": "https://example.invalid/teachers/access/token"}


def test_teacher_email_dedupe_suppression_returns_false(client):
    with patch("backend.mail_service._recent_sent", return_value=True), patch("backend.mail_service._log_email_event"):
        assert send_notification_email("test@example.invalid", "Access", TEMPLATE, CONTEXT,
                                       purpose="school_teacher_access", structure_id=1,
                                       require_actual_delivery=True) is False


def test_teacher_email_rate_limit_suppression_returns_false(client):
    with patch("backend.mail_service._recent_sent", return_value=False), patch("backend.mail_service._count_sent", return_value=999), patch("backend.mail_service._log_email_event"):
        assert send_notification_email("test@example.invalid", "Access", TEMPLATE, CONTEXT,
                                       purpose="school_teacher_access", structure_id=1,
                                       require_actual_delivery=True) is False


def test_teacher_email_mock_suppression_returns_false(client):
    with patch("backend.mail_service._recent_sent", return_value=False), patch("backend.mail_service._count_sent", return_value=0), patch("backend.mail_service._log_email_event"), patch.dict("os.environ", {"MAIL_MOCK": "true"}):
        assert send_notification_email("test@example.invalid", "Access", TEMPLATE, CONTEXT,
                                       purpose="school_teacher_access", structure_id=1,
                                       require_actual_delivery=True) is False

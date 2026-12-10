from unittest.mock import patch

from backend.mail_service import send_notification_email

TEMPLATE = "emails/school_teacher_magic_link.html"
CONTEXT = {
    "teacher_name": "Test",
    "teacher_link": "https://example.invalid/teachers/access/token",
}


def test_teacher_resend_ambiguous_does_not_fallback_to_smtp(client):
    with (
        patch("backend.mail_service._recent_sent", return_value=False),
        patch("backend.mail_service._count_sent", return_value=0),
        patch("backend.mail_service._log_email_event"),
        patch("backend.mail_service._send_via_resend", return_value="ambiguous"),
        patch("backend.mail_service.smtplib.SMTP") as smtp,
        patch("backend.mail_service.smtplib.SMTP_SSL") as smtp_ssl,
    ):
        result = send_notification_email(
            "test@example.invalid",
            "Teacher access",
            TEMPLATE,
            CONTEXT,
            purpose="school_teacher_access",
            structure_id=1,
            require_actual_delivery=True,
        )

        assert result is False
        smtp.assert_not_called()
        smtp_ssl.assert_not_called()

from unittest.mock import patch

import pytest

from backend.mail_service import send_notification_email

TEMPLATE = "emails/school_teacher_magic_link.html"
CONTEXT = {
    "teacher_name": "Test",
    "teacher_link": "https://example.invalid/teachers/access/token",
}


def test_teacher_resend_ambiguous_does_not_fallback_to_smtp(client, monkeypatch):
    monkeypatch.delenv("MAIL_MOCK", raising=False)
    monkeypatch.setenv("RESEND_API_KEY", "synthetic-resend-key")
    client.application.config["MAIL_DEFAULT_SENDER"] = "sender@example.invalid"

    with (
        client.application.test_request_context("/teachers/"),
        patch("backend.mail_service._recent_sent", return_value=False),
        patch("backend.mail_service._count_sent", return_value=0),
        patch("backend.mail_service._log_email_event"),
        patch(
            "backend.mail_service._send_via_resend", return_value="ambiguous"
        ) as resend,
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
            structured_result=True,
        )

        assert result == "ambiguous"
        resend.assert_called_once()
        smtp.assert_not_called()
        smtp_ssl.assert_not_called()


@pytest.mark.parametrize("purpose", ["school_teacher_access", "generic"])
def test_smtp_diagnostics_redact_school_access_email(
    client, monkeypatch, tmp_path, caplog, purpose
):
    marker = "https://example.invalid/synthetic-auth-link-marker"
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MAIL_MOCK", raising=False)
    client.application.config.update(
        MAIL_SERVER="smtp.example.invalid",
        MAIL_PORT=587,
        MAIL_USERNAME="sender@example.invalid",
        MAIL_PASSWORD="synthetic-mail-password",
        MAIL_DEFAULT_SENDER="sender@example.invalid",
        MAIL_USE_TLS=True,
        MAIL_USE_SSL=False,
    )

    with (
        client.application.test_request_context("/teachers/"),
        patch("backend.mail_service._recent_sent", return_value=False),
        patch("backend.mail_service._count_sent", return_value=0),
        patch("backend.mail_service._log_email_event"),
        patch("backend.mail_service._send_via_resend", return_value="not_accepted"),
        patch("backend.mail_service.smtplib.SMTP") as smtp,
    ):
        provider = smtp.return_value
        provider.send_message.side_effect = OSError(marker)
        result = send_notification_email(
            "teacher@example.invalid",
            "Teacher access",
            TEMPLATE,
            {"teacher_name": "Synthetic teacher", "teacher_link": marker},
            purpose=purpose,
            structure_id=1,
            require_actual_delivery=True,
            structured_result=True,
        )
        provider.send_message.assert_called_once()
        message = provider.send_message.call_args.args[0]
        assert marker in message.get_body(preferencelist=("html",)).get_content()

    assert result == "ambiguous"
    diagnostics = (tmp_path / "sent_emails.txt").read_text(encoding="utf-8")
    assert "[Sensitive email body redacted]" in diagnostics
    assert marker not in diagnostics
    assert marker not in caplog.text

"""No network, no real mail: fail-closed and BG/FR notifications."""

from types import SimpleNamespace
from unittest.mock import patch
from backend.helpchain_backend.src.services.parent_email_notifications import (
    notify_parent_contacts,
)


def test_disabled_sends_nothing(app):
    with app.test_request_context("/admin/parent-communications/"):
        app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = False
        with patch(
            "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification"
        ) as send:
            assert (
                notify_parent_contacts(
                    [
                        SimpleNamespace(
                            email="a@example.invalid",
                            preferred_locale="bg",
                            structure_id=1,
                        )
                    ],
                    kind="announcement",
                    school_name="Test school",
                )
                == 0
            )
            send.assert_not_called()


def test_enabled_queues_neutral_bilingual_messages_without_content(app):
    contacts = [
        SimpleNamespace(
            email="bg@example.invalid", preferred_locale="bg", structure_id=1
        ),
        SimpleNamespace(
            email="fr@example.invalid", preferred_locale="fr", structure_id=1
        ),
    ]
    with app.test_request_context("/admin/parent-communications/"):
        app.config["PARENT_COMMUNICATION_EMAIL_ENABLED"] = True
        app.config["PARENT_COMMUNICATION_PUBLIC_URL"] = (
            "https://school.example.invalid/parents/"
        )
        app.config["PARENT_COMMUNICATION_EMAIL_ALLOWLIST"] = (
            "bg@example.invalid,fr@example.invalid"
        )
        with patch(
            "backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification"
        ) as send:
            assert (
                notify_parent_contacts(
                    contacts, kind="announcement", school_name="Test school"
                )
                == 2
            )
            assert send.call_count == 2
            assert "Ново" in send.call_args_list[0].kwargs["subject"]
            assert "Nouveau" in send.call_args_list[1].kwargs["subject"]
            for call in send.call_args_list:
                assert call.kwargs["template"] == "emails/parent_school_notice.html"
                assert "body" not in call.kwargs["context"]
                assert "token" not in call.kwargs["context"]
                assert (
                    call.kwargs["context"]["portal_url"]
                    == "https://school.example.invalid/parents/"
                )
            assert (
                notify_parent_contacts(
                    contacts[:1], kind="event", school_name="Test school"
                )
                == 1
            )
            assert "събитие" in send.call_args.kwargs["subject"]


def test_admin_queue_feedback_does_not_claim_delivery(app):
    from flask import get_flashed_messages
    from unittest.mock import patch
    from backend.helpchain_backend.src.routes.parent_portal import (
        _flash_parent_email_queue_result,
    )

    for queued, category, expected in (
        (0, "warning", "Aucun e-mail"),
        (1, "warning", "1/2"),
        (2, "success", "non confirmee"),
    ):
        with app.test_request_context("/admin/parent-communications/?lang=fr"):
            with patch(
                "backend.helpchain_backend.src.routes.parent_portal._parent_locale",
                return_value="fr",
            ):
                _flash_parent_email_queue_result(queued, 2)
                messages = get_flashed_messages(with_categories=True)
                assert messages[-1][0] == category
                assert expected in messages[-1][1]

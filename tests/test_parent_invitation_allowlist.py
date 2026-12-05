from unittest.mock import patch
from types import SimpleNamespace
from flask import Flask
from backend.helpchain_backend.src.routes.parent_portal import _queue_invitation


def test_invitation_denied_without_allowlist():
    app = Flask(__name__)
    app.config.update(PARENT_COMMUNICATION_EMAIL_ENABLED=True,
                      PARENT_COMMUNICATION_EMAIL_ALLOWLIST='')
    contact = SimpleNamespace(email='other@example.invalid', preferred_locale='bg', structure_id=1)
    with app.app_context(), patch('backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification') as send:
        _queue_invitation(contact)
        send.assert_not_called()


def test_invitation_denied_outside_allowlist():
    app = Flask(__name__)
    app.config.update(PARENT_COMMUNICATION_EMAIL_ENABLED=True,
                      PARENT_COMMUNICATION_EMAIL_ALLOWLIST='allowed@example.invalid')
    contact = SimpleNamespace(email='other@example.invalid', preferred_locale='bg', structure_id=1)
    with app.app_context(), patch('backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification') as send:
        _queue_invitation(contact)
        send.assert_not_called()


def test_invitation_allowed_for_exact_address():
    app = Flask(__name__)
    app.config.update(PARENT_COMMUNICATION_EMAIL_ENABLED=True,
                      PARENT_COMMUNICATION_EMAIL_ALLOWLIST='allowed@example.invalid')
    contact = SimpleNamespace(id=42, email='allowed@example.invalid', preferred_locale='bg', structure_id=1)
    with app.test_request_context(), patch('backend.helpchain_backend.src.services.notification_jobs.enqueue_email_notification') as send:
        _queue_invitation(contact)
        send.assert_called_once()
        assert send.call_args.kwargs['recipient'] == 'allowed@example.invalid'
        assert send.call_args.kwargs['context']['locale'] == 'bg'
        assert 'parent_link' not in send.call_args.kwargs['context']

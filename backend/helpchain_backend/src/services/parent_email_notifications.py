"""School notification emails. Fail closed in local mode and never include message content."""
from __future__ import annotations

from flask import current_app, url_for
from urllib.parse import urlparse


def notify_parent_contacts(contacts, *, kind: str, school_name: str) -> int:
    """Queue neutral BG/FR notifications only when explicitly enabled.

    This is called after publication is committed. A delivery failure must not
    roll back the published announcement/event. No message bodies or tokens.
    """
    if not current_app.config.get('PARENT_COMMUNICATION_EMAIL_ENABLED', False):
        return 0
    if kind not in ('announcement', 'event'):
        raise ValueError('invalid notification kind')
    # A private/local address must never be embedded in an external email.
    portal_url = (current_app.config.get('PARENT_COMMUNICATION_PUBLIC_URL') or '').strip()
    parsed = urlparse(portal_url)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.hostname in ('localhost', '127.0.0.1'):
        current_app.logger.warning('Parent email suppressed: public HTTPS portal URL is not configured')
        return 0
    # Explicit test allowlist prevents accidentally mailing all school parents.
    allowed = {e.strip().lower() for e in str(current_app.config.get('PARENT_COMMUNICATION_EMAIL_ALLOWLIST') or '').split(',') if e.strip()}
    if not allowed:
        current_app.logger.warning('Parent email suppressed: recipient allowlist is empty')
        return 0
    from .notification_jobs import enqueue_email_notification
    count = 0
    for contact in contacts:
        if contact.email.strip().lower() not in allowed:
            continue
        locale = 'bg' if contact.preferred_locale == 'bg' else 'fr'
        if kind == 'announcement':
            subject = ('Ново съобщение от училището' if locale == 'bg' else "Nouveau message de l’école")
        else:
            subject = ('Ново училищно събитие' if locale == 'bg' else 'Nouvel événement scolaire')
        try:
            enqueue_email_notification(
                recipient=contact.email,
                subject=subject,
                template='emails/parent_school_notice.html',
                context={'school_name': school_name, 'locale': locale, 'portal_url': portal_url, 'kind': kind},
                purpose='parent_school_' + kind,
                structure_id=contact.structure_id,
            )
            count += 1
        except Exception:
            current_app.logger.exception('Parent email notification enqueue failed (recipient hidden)')
    return count

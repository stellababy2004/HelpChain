"""Synthetic school admin -> parent -> acknowledgement, isolated pytest database."""
import re
from datetime import timedelta
from backend.models import AdminUser, Structure, utc_now
from backend.helpchain_backend.src.models.parent_communication import ParentContact, SchoolAnnouncement, AnnouncementRecipient


def _csrf(html):
    found = re.search(rb'value=[\'"]([^\'"]+)', html.split(b'name=csrf_token', 1)[1]) if b'name=csrf_token' in html else re.search(rb'name=[\'"]csrf_token[\'"]\s+value=[\'"]([^\'"]+)', html)
    assert found, 'CSRF input missing'
    return found.group(1).decode()


def test_school_publishes_parent_reads_and_acknowledges(app, client, session):
    school = Structure(name='Synthetic Vasil Levski school', slug='synthetic-school-e2e')
    session.add(school)
    session.flush()
    admin = AdminUser(username='synthetic-school-admin', email='school-admin@example.invalid', password_hash='x', role='admin', structure=school, is_active=True, mfa_enabled=True, totp_secret='test-only')
    parent = ParentContact(structure_id=school.id, email='school-parent@example.invalid', preferred_locale='bg')
    session.add_all([admin, parent]); session.commit()
    school_admin = app.test_client()
    with school_admin.session_transaction() as state:
        state.update({'_user_id': str(admin.id), 'user_id': admin.id, 'role': 'admin', 'is_authenticated': True, 'is_admin': True, 'admin_logged_in': True, 'admin_id': admin.id, 'mfa_required': True, app.config.get('MFA_SESSION_KEY', 'mfa_ok'): True, 'mfa_ok_until': (utc_now() + timedelta(minutes=30)).isoformat(), 'admin_mfa_last_verified': 4102444800, 'admin_mfa_user_id': admin.id})
        state['admin_auth_version'] = admin.auth_version
    app.config['WTF_CSRF_ENABLED'] = True
    page = school_admin.get('/admin/parent-communications/?lang=bg')
    assert page.status_code == 200
    assert 'Synthetic Vasil Levski school'.encode() in page.data
    response = school_admin.post('/admin/parent-communications/announcements', data={'csrf_token': _csrf(page.data), 'title': 'Тестово съобщение', 'body': 'Само синтетични данни', 'parent_contact_id': str(parent.id)})
    assert response.status_code == 303
    announcement = SchoolAnnouncement.query.filter_by(structure_id=school.id, title='Тестово съобщение').one()
    parent_browser = client
    with parent_browser.session_transaction() as state:
        state.update({'parent_contact_id': parent.id, 'parent_structure_id': school.id, 'parent_authenticated': True})
    home = parent_browser.get('/parents/home?lang=bg')
    assert home.status_code == 200
    assert 'Тестово съобщение'.encode() in home.data
    assert 'Synthetic Vasil Levski school'.encode() in home.data
    # CSRF behavior is independently covered in test_parent_security_csrf.py.
    app.config['WTF_CSRF_ENABLED'] = False
    ack = parent_browser.post(f'/parents/announcements/{announcement.id}/ack')
    assert ack.status_code == 303
    recipient = AnnouncementRecipient.query.filter_by(announcement_id=announcement.id, parent_contact_id=parent.id).one()
    assert recipient.acknowledged_at is not None
    assert parent_browser.get('/parents/home?lang=bg').status_code == 200

"""End-to-end class-scoped publishing checks using synthetic contacts."""
from backend.models import AdminUser, Structure
from backend.helpchain_backend.src.models.parent_communication import ParentContact
from backend.helpchain_backend.src.models.school_lessons import SchoolClass, SchoolLesson
from backend.helpchain_backend.src.models.school_class_membership import SchoolClassParentMembership
from backend.models import utc_now
from backend.helpchain_backend.src.models.school_private_file import SchoolPrivateLessonFile
from backend.helpchain_backend.src.services import school_object_storage as storage
from backend.helpchain_backend.src.models.school_teacher import SchoolTeacher
def _login(client, admin):
    with client.session_transaction() as state:
        state["_user_id"] = str(admin.id)
        state["user_id"] = admin.id
        state["admin_id"] = admin.id
        state["admin_user_id"] = admin.id
        state["role"] = admin.role
        state["is_authenticated"] = True
        state["is_admin"] = True
        state["admin_logged_in"] = True


def _parent_login(client, parent):
    with client.session_transaction() as state:
        state.clear()
        state["parent_contact_id"] = parent.id
        state["parent_structure_id"] = parent.structure_id
        state["parent_authenticated"] = True


def test_publish_and_parent_class_visibility(client, session, app):
    school = Structure(name="Lesson test school", slug="lesson-test-school")
    other_school = Structure(name="Other lesson school", slug="other-lesson-school")
    session.add_all([school, other_school])
    session.flush()
    admin = AdminUser(username="lesson-publish-admin", email="lesson-publish-admin@test.local",
                      password_hash="x", role="admin", structure_id=school.id, is_active=True)
    own = SchoolClass(structure_id=school.id, name="Class A")
    second = SchoolClass(structure_id=school.id, name="Class B")
    foreign = SchoolClass(structure_id=other_school.id, name="Class C")
    p1 = ParentContact(structure_id=school.id, email="lesson-parent1@test.local")
    p2 = ParentContact(structure_id=school.id, email="lesson-parent2@test.local")
    outsider = ParentContact(structure_id=other_school.id, email="lesson-parent3@test.local")
    session.add_all([admin, own, second, foreign, p1, p2, outsider])
    session.flush()
    lesson = SchoolLesson(structure_id=school.id, class_id=own.id, created_by_admin_id=admin.id,
                          subject="Math", title="Visible only to A", lesson_date=utc_now().date())
    other_lesson = SchoolLesson(structure_id=school.id, class_id=second.id, created_by_admin_id=admin.id,
                                subject="Math", title="Private class B", lesson_date=utc_now().date(),
                                published_at=utc_now())
    session.add_all([lesson, other_lesson])
    session.commit()
    admin_client = app.test_client()
    _login(admin_client, admin)
    base = "/admin/parent-communications/lessons"
    assert admin_client.get(base).status_code == 200
    assert admin_client.post(base + "/memberships", data={"class_id": own.id, "parent_contact_id": outsider.id}).status_code == 404
    assert admin_client.post(base + "/memberships", data={"class_id": foreign.id, "parent_contact_id": p1.id}).status_code == 404
    assert admin_client.post(base + "/memberships", data={"class_id": own.id, "parent_contact_id": p1.id}).status_code == 303
    assert admin_client.post(base + "/memberships", data={"class_id": own.id, "parent_contact_id": p1.id}).status_code == 303
    assert SchoolClassParentMembership.query.count() == 1
    assert admin_client.post(base + f"/{lesson.id}/publish").status_code == 303
    assert SchoolLesson.query.get(lesson.id).published_at is not None
    _parent_login(client, p1)
    response = client.get("/parents/lessons")
    assert response.status_code == 200
    assert b"Visible only to A" in response.data
    assert b"Private class B" not in response.data
    _parent_login(client, p2)
    assert b"Visible only to A" not in client.get("/parents/lessons").data
    _parent_login(client, outsider)
    assert b"Visible only to A" not in client.get("/parents/lessons").data


def test_remove_membership_revokes_lesson_and_file_access(client, session, app, monkeypatch):
    school = Structure(name="Removal test school", slug="removal-test-school")
    other = Structure(name="Removal foreign school", slug="removal-foreign-school")
    session.add_all([school, other])
    session.flush()
    admin = AdminUser(username="removal-admin", email="removal-admin@test.local",
                      password_hash="x", role="admin", structure_id=school.id, is_active=True)
    klass = SchoolClass(structure_id=school.id, name="Class A")
    parent = ParentContact(structure_id=school.id, email="removal-parent@test.local")
    teacher = SchoolTeacher(structure_id=school.id, email="removal-teacher@test.invalid",
                            display_name="Test teacher", is_active=True)
    session.add_all([admin, klass, parent, teacher])
    session.flush()
    lesson = SchoolLesson(structure_id=school.id, class_id=klass.id,
                          created_by_admin_id=admin.id, subject="Math", title="Removal lesson",
                          lesson_date=utc_now().date(), published_at=utc_now())
    session.add(lesson)
    session.flush()
    item = SchoolPrivateLessonFile(structure_id=school.id, lesson_id=lesson.id,
                                   uploaded_by_teacher_id=teacher.id, label="Removal PDF", object_key=storage.private_object_key(
                                       structure_id=school.id, lesson_id=lesson.id,
                                       content_type="application/pdf"),
                                   content_type="application/pdf", size_bytes=10)
    membership = SchoolClassParentMembership(structure_id=school.id,
                                              class_id=klass.id, parent_contact_id=parent.id)
    session.add_all([item, membership])
    session.commit()
    monkeypatch.setattr(storage, "signed_download_url", lambda **_: "https://example.invalid/signed")
    admin_client = app.test_client()
    _login(admin_client, admin)
    path = f"/admin/parent-communications/lessons/memberships/{membership.id}/remove"
    assert admin_client.get(path).status_code == 405
    assert admin_client.post(path.replace(str(membership.id), "999999999")).status_code == 404
    _parent_login(client, parent)
    assert b"Removal lesson" in client.get("/parents/lessons").data
    assert client.get(f"/parents/lessons/files/{item.id}").status_code == 303
    assert admin_client.post(path).status_code == 303
    assert SchoolClassParentMembership.query.filter_by(id=membership.id).first() is None
    assert ParentContact.query.filter_by(id=parent.id, is_active=True).first() is not None
    assert b"Removal lesson" not in client.get("/parents/lessons").data
    assert client.get(f"/parents/lessons/files/{item.id}").status_code == 404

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
        state["admin_auth_version"] = admin.auth_version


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


def test_removing_one_of_two_class_memberships_preserves_only_other_class_access(
    client, session, app, monkeypatch
):
    school = Structure(name="Two-class school", slug="two-class-school")
    foreign_school = Structure(name="Two-class foreign", slug="two-class-foreign")
    session.add_all([school, foreign_school])
    session.flush()

    admin = AdminUser(
        username="two-class-admin",
        email="two-class-admin@test.local",
        password_hash="x",
        role="admin",
        structure_id=school.id,
        is_active=True,
    )
    class_a = SchoolClass(structure_id=school.id, name="Class A")
    class_b = SchoolClass(structure_id=school.id, name="Class B")
    foreign_class = SchoolClass(structure_id=foreign_school.id, name="Foreign class")
    parent = ParentContact(structure_id=school.id, email="two-class-parent@test.local")
    foreign_parent = ParentContact(
        structure_id=foreign_school.id, email="two-class-foreign-parent@test.local"
    )
    teacher = SchoolTeacher(
        structure_id=school.id,
        email="two-class-teacher@test.invalid",
        display_name="Test teacher",
        is_active=True,
    )
    session.add_all(
        [
            admin,
            class_a,
            class_b,
            foreign_class,
            parent,
            foreign_parent,
            teacher,
        ]
    )
    session.flush()

    lesson_a = SchoolLesson(
        structure_id=school.id,
        class_id=class_a.id,
        created_by_admin_id=admin.id,
        subject="Math",
        title="Class A lesson",
        lesson_date=utc_now().date(),
        published_at=utc_now(),
    )
    lesson_b = SchoolLesson(
        structure_id=school.id,
        class_id=class_b.id,
        created_by_admin_id=admin.id,
        subject="Science",
        title="Class B lesson",
        lesson_date=utc_now().date(),
        published_at=utc_now(),
    )
    foreign_lesson = SchoolLesson(
        structure_id=foreign_school.id,
        class_id=foreign_class.id,
        created_by_admin_id=admin.id,
        subject="History",
        title="Foreign lesson",
        lesson_date=utc_now().date(),
        published_at=utc_now(),
    )
    session.add_all([lesson_a, lesson_b, foreign_lesson])
    session.flush()

    file_a = SchoolPrivateLessonFile(
        structure_id=school.id,
        lesson_id=lesson_a.id,
        uploaded_by_teacher_id=teacher.id,
        label="Class A PDF",
        object_key=storage.private_object_key(
            structure_id=school.id, lesson_id=lesson_a.id, content_type="application/pdf"
        ),
        content_type="application/pdf",
        size_bytes=10,
    )
    file_b = SchoolPrivateLessonFile(
        structure_id=school.id,
        lesson_id=lesson_b.id,
        uploaded_by_teacher_id=teacher.id,
        label="Class B PDF",
        object_key=storage.private_object_key(
            structure_id=school.id, lesson_id=lesson_b.id, content_type="application/pdf"
        ),
        content_type="application/pdf",
        size_bytes=10,
    )
    membership_a = SchoolClassParentMembership(
        structure_id=school.id, class_id=class_a.id, parent_contact_id=parent.id
    )
    membership_b = SchoolClassParentMembership(
        structure_id=school.id, class_id=class_b.id, parent_contact_id=parent.id
    )
    session.add_all([file_a, file_b, membership_a, membership_b])
    session.commit()

    monkeypatch.setattr(
        storage, "signed_download_url", lambda **_: "https://example.invalid/signed"
    )
    _parent_login(client, parent)
    initial_lessons = client.get("/parents/lessons")
    assert initial_lessons.status_code == 200
    assert b"Class A lesson" in initial_lessons.data
    assert b"Class B lesson" in initial_lessons.data
    assert b"Foreign lesson" not in initial_lessons.data
    assert client.get(f"/parents/lessons/files/{file_a.id}").status_code == 303
    assert client.get(f"/parents/lessons/files/{file_b.id}").status_code == 303

    assert (
        SchoolClassParentMembership.query.filter_by(
            id=membership_a.id, structure_id=school.id
        ).first()
        is not None
    )
    session.delete(membership_a)
    session.commit()
    assert SchoolClassParentMembership.query.filter_by(id=membership_a.id).first() is None
    assert SchoolClassParentMembership.query.filter_by(id=membership_b.id).first() is not None
    assert ParentContact.query.filter_by(id=parent.id, is_active=True).first() is not None

    _parent_login(client, parent)
    remaining_lessons = client.get("/parents/lessons")
    assert b"Class A lesson" not in remaining_lessons.data
    assert b"Class B lesson" in remaining_lessons.data
    assert client.get(f"/parents/lessons/files/{file_a.id}").status_code == 404
    assert client.get(f"/parents/lessons/files/{file_b.id}").status_code == 303

    foreign_client = app.test_client()
    _parent_login(foreign_client, foreign_parent)
    assert b"Class A lesson" not in foreign_client.get("/parents/lessons").data
    assert b"Class B lesson" not in foreign_client.get("/parents/lessons").data
    assert foreign_client.get(f"/parents/lessons/files/{file_a.id}").status_code == 404
    assert foreign_client.get(f"/parents/lessons/files/{file_b.id}").status_code == 404

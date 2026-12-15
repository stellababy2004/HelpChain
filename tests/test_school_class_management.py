"""Admin class management must never cascade-delete school records."""

from backend.models import AdminUser, Structure, utc_now
from backend.helpchain_backend.src.models.school_lessons import (
    SchoolClass,
    SchoolLesson,
)
from tests.test_school_lessons import _login


def test_class_management(client, session, app):
    own = Structure(name="Class management", slug="class-management")
    other = Structure(name="Other class management", slug="other-class-management")
    session.add_all([own, other])
    session.flush()
    admin = AdminUser(
        username="class-manager",
        email="class-manager@test.local",
        password_hash="x",
        role="admin",
        structure_id=own.id,
        is_active=True,
    )
    empty = SchoolClass(structure_id=own.id, name="Empty")
    occupied = SchoolClass(structure_id=own.id, name="Occupied")
    foreign = SchoolClass(structure_id=other.id, name="Foreign")
    session.add_all([admin, empty, occupied, foreign])
    session.flush()
    lesson = SchoolLesson(
        structure_id=own.id,
        class_id=occupied.id,
        created_by_admin_id=admin.id,
        subject="Math",
        title="Keep",
        lesson_date=utc_now().date(),
    )
    session.add(lesson)
    session.commit()
    empty_id, occupied_id, foreign_id, lesson_id = (
        empty.id,
        occupied.id,
        foreign.id,
        lesson.id,
    )
    _login(client, admin)
    base = "/admin/parent-communications/lessons/classes"
    assert (
        client.post(f"{base}/{foreign_id}/rename", data={"name": "No"}).status_code
        == 404
    )
    assert (
        client.post(
            f"{base}/{foreign_id}/delete", data={"confirm_delete": "yes"}
        ).status_code
        == 404
    )
    assert (
        client.post(f"{base}/{empty_id}/rename", data={"name": "Occupied"}).status_code
        == 409
    )
    assert (
        client.post(f"{base}/{empty_id}/rename", data={"name": " "}).status_code == 400
    )
    assert (
        client.post(f"{base}/{empty_id}/rename", data={"name": "Renamed"}).status_code
        == 303
    )
    session.refresh(empty)
    assert empty.name == "Renamed"
    assert client.post(f"{base}/{empty_id}/delete").status_code == 400
    assert (
        client.post(
            f"{base}/{occupied_id}/delete", data={"confirm_delete": "yes"}
        ).status_code
        == 409
    )
    assert session.get(SchoolLesson, lesson_id) is not None
    page = client.get("/admin/parent-communications/lessons?lang=fr")
    assert page.status_code == 200
    assert b"Gestion des classes" in page.data
    assert f"{base}/{empty_id}/delete".encode() in page.data
    assert f"{base}/{occupied_id}/delete".encode() not in page.data
    app.config["WTF_CSRF_ENABLED"] = True
    assert (
        client.post(
            f"{base}/{empty_id}/delete", data={"confirm_delete": "yes"}
        ).status_code
        == 400
    )
    app.config["WTF_CSRF_ENABLED"] = False
    assert (
        client.post(
            f"{base}/{empty_id}/delete", data={"confirm_delete": "yes"}
        ).status_code
        == 303
    )
    assert session.get(SchoolClass, empty_id) is None
    assert session.get(SchoolClass, occupied_id) is not None
    assert session.get(SchoolClass, foreign_id) is not None
    assert session.get(SchoolLesson, lesson_id) is not None


def test_each_class_dependency_blocks_deletion(client, session):
    from backend.helpchain_backend.src.models.parent_communication import (
        ParentContact,
        SchoolEvent,
        SchoolEventClass,
    )
    from backend.helpchain_backend.src.models.school_class_membership import (
        SchoolClassParentMembership,
    )
    from backend.helpchain_backend.src.models.school_teacher import (
        SchoolTeacher,
        SchoolTeacherClassGrant,
    )
    from backend.helpchain_backend.src.models.school_teacher_event import (
        SchoolTeacherClassEvent,
    )
    from backend.helpchain_backend.src.models.school_gallery import SchoolGalleryAlbum

    school = Structure(name="Dependency school", slug="dependency-school")
    session.add(school)
    session.flush()
    sid = school.id
    admin = AdminUser(
        username="dependency-admin",
        email="dependency-admin@test.local",
        password_hash="x",
        role="admin",
        structure_id=sid,
        is_active=True,
    )
    teacher = SchoolTeacher(
        structure_id=sid,
        email="teacher@example.invalid",
        display_name="Teacher",
        is_active=True,
    )
    parent = ParentContact(structure_id=sid, email="parent@example.invalid")
    classes = [SchoolClass(structure_id=sid, name=f"Class {i}") for i in range(5)]
    session.add_all([admin, teacher, parent, *classes])
    session.flush()
    event = SchoolEvent(
        structure_id=sid,
        created_by_admin_id=admin.id,
        title="Event",
        audience_scope="class",
        starts_at=utc_now(),
    )
    session.add(event)
    session.flush()
    dependencies = [
        SchoolClassParentMembership(
            structure_id=sid, class_id=classes[0].id, parent_contact_id=parent.id
        ),
        SchoolTeacherClassGrant(
            structure_id=sid, class_id=classes[1].id, teacher_id=teacher.id
        ),
        SchoolTeacherClassEvent(
            structure_id=sid,
            class_id=classes[2].id,
            created_by_teacher_id=teacher.id,
            title="Exam",
            kind="exam",
            starts_at=utc_now(),
        ),
        SchoolEventClass(structure_id=sid, class_id=classes[3].id, event_id=event.id),
        SchoolGalleryAlbum(
            structure_id=sid,
            class_id=classes[4].id,
            created_by_admin_id=admin.id,
            title="Album",
        ),
    ]
    session.add_all(dependencies)
    session.commit()
    _login(client, admin)
    for klass, dependency in zip(classes, dependencies):
        class_id, dependency_id = klass.id, dependency.id
        path = f"/admin/parent-communications/lessons/classes/{class_id}/delete"
        assert client.post(path, data={"confirm_delete": "yes"}).status_code == 409
        assert session.get(SchoolClass, class_id) is not None
        assert session.get(type(dependency), dependency_id) is not None

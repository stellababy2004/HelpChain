from backend.mail_service import _validate_email_context


def test_teacher_invite_email_context_contract():
    context = {
        "teacher_name": "Example Teacher",
        "teacher_link": "https://ecole.example.invalid/teachers/access/temporary",
    }
    assert _validate_email_context("emails/school_teacher_magic_link.html", context) == context
    try:
        _validate_email_context("emails/school_teacher_magic_link.html",
                                {**context, "internal_note": "secret"})
    except ValueError:
        pass
    else:
        raise AssertionError("Unexpected email context was accepted")


def test_teacher_invite_email_template_renders(app):
    from flask import render_template
    with app.test_request_context("/teachers/"):
        html = render_template("emails/school_teacher_magic_link.html",
                               teacher_name="Example Teacher",
                               teacher_link="https://ecole.example.invalid/teachers/access/temporary")
    assert "https://ecole.example.invalid/teachers/access/temporary" in html
    assert "15" in html

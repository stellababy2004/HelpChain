from pathlib import Path


def test_school_lesson_delete_blocked_label_is_utf8():
    template = Path("templates/school_lessons_admin.html").read_text(encoding="utf-8")
    bg = "\\u0418\\u0437\\u0442\\u0440\\u0438\\u0432\\u0430\\u043d\\u0435\\u0442\\u043e \\u0435 \\u0431\\u043b\\u043e\\u043a\\u0438\\u0440\\u0430\\u043d\\u043e: \\u0443\\u0440\\u043e\\u043a\\u044a\\u0442 \\u0438\\u043c\\u0430 PDF \\u0444\\u0430\\u0439\\u043b.".encode(
        "ascii"
    ).decode(
        "unicode_escape"
    )
    fr = "Suppression bloqu\\u00e9e : ce cours contient un PDF.".encode("ascii").decode(
        "unicode_escape"
    )
    assert bg in template
    assert fr in template
    assert "??????????? ? ?????????" not in template
    assert "Suppression bloqu?e" not in template

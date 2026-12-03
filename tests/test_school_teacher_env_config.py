"""Teacher invitations must be opt-in from deployment environment."""
import importlib


def test_teacher_invitations_default_off(monkeypatch):
    monkeypatch.delenv("SCHOOL_TEACHER_INVITATIONS_ENABLED", raising=False)
    monkeypatch.delenv("SCHOOL_TEACHER_EMAIL_ALLOWLIST", raising=False)
    from backend.helpchain_backend.src import config
    cls = importlib.reload(config).Config
    assert cls.SCHOOL_TEACHER_INVITATIONS_ENABLED is False
    assert cls.SCHOOL_TEACHER_EMAIL_ALLOWLIST == ""


def test_teacher_invitations_env_opt_in(monkeypatch):
    monkeypatch.setenv("SCHOOL_TEACHER_INVITATIONS_ENABLED", "true")
    monkeypatch.setenv("SCHOOL_TEACHER_EMAIL_ALLOWLIST", "teacher@test.invalid")
    from backend.helpchain_backend.src import config
    cls = importlib.reload(config).Config
    assert cls.SCHOOL_TEACHER_INVITATIONS_ENABLED is True
    assert cls.SCHOOL_TEACHER_EMAIL_ALLOWLIST == "teacher@test.invalid"

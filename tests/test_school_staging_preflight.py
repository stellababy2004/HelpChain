from scripts.school_staging_preflight import check


def base():
    return {
        "DATABASE_URL": "postgresql://example.invalid/school",
        "SECRET_KEY": "test-only-dedicated-secret",
        "PARENT_COMMUNICATION_EMAIL_ENABLED": "true",
        "PARENT_COMMUNICATION_EMAIL_ALLOWLIST": "test@example.invalid",
        "MAIL_MOCK": "0",
    }


def test_valid_configuration_shape():
    assert check(base()) == []


def test_rejects_missing_db():
    env = base()
    env.pop("DATABASE_URL")
    assert any("PostgreSQL" in error for error in check(env))


def test_rejects_missing_secret():
    env = base()
    env.pop("SECRET_KEY")
    assert any("SECRET_KEY" in error for error in check(env))


def test_rejects_missing_allowlist():
    env = base()
    env.pop("PARENT_COMMUNICATION_EMAIL_ALLOWLIST")
    assert any("ALLOWLIST" in error for error in check(env))


def test_rejects_mock_delivery():
    env = base()
    env["MAIL_MOCK"] = "true"
    assert any("real mail" in error for error in check(env))


def test_rejects_destructive_selfheal():
    env = base()
    env["HC_SELFHEAL_ALLOW_DESTRUCTIVE"] = "true"
    assert any("self-heal" in error for error in check(env))


def test_rejects_teacher_invites_without_allowlist():
    env = base()
    env["SCHOOL_TEACHER_INVITATIONS_ENABLED"] = "true"
    assert any("SCHOOL_TEACHER_EMAIL_ALLOWLIST" in error for error in check(env))

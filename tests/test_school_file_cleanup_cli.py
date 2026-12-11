"""The cleanup command must fail closed unless explicitly enabled for school."""


def test_cleanup_command_refuses_default_runtime(app, monkeypatch):
    monkeypatch.delenv("HC_ECOLE_STAGING", raising=False)
    monkeypatch.delenv("SCHOOL_FILE_CLEANUP_ENABLED", raising=False)
    result = app.test_cli_runner().invoke(args=["school-files.cleanup"])
    assert result.exit_code != 0
    assert "disabled outside explicitly approved school runtime" in str(
        result.exception
    )


def test_cleanup_command_requires_both_flags(app, monkeypatch):
    monkeypatch.setenv("HC_ECOLE_STAGING", "1")
    monkeypatch.delenv("SCHOOL_FILE_CLEANUP_ENABLED", raising=False)
    result = app.test_cli_runner().invoke(args=["school-files.cleanup"])
    assert result.exit_code != 0

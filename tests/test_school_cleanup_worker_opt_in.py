"""Main HelpChain worker must never delete school PDFs by default."""

from backend.scripts.run_notification_job_processor import school_cleanup_enabled


def test_school_cleanup_worker_opt_in():
    assert not school_cleanup_enabled({})
    assert not school_cleanup_enabled({"HC_ECOLE_STAGING": "1"})
    assert not school_cleanup_enabled({"SCHOOL_FILE_CLEANUP_ENABLED": "true"})
    assert not school_cleanup_enabled(
        {"HC_ECOLE_STAGING": "0", "SCHOOL_FILE_CLEANUP_ENABLED": "true"}
    )
    assert school_cleanup_enabled(
        {"HC_ECOLE_STAGING": "1", "SCHOOL_FILE_CLEANUP_ENABLED": "true"}
    )

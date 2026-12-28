"""Dependency identity and fail-closed regression tests."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from security_release_gate import finding_context_digest, finding_identity_key
from security_release_gate_collect import deduplicate_findings, evidence_finding_key

BASE = {
    "scanner": "pip-audit",
    "rule": "CVE-2026-137940",
    "package": "pillow",
    "package_version": "13.0.0",
    "manifest": "requirements.txt",
}


def test_collector_evaluator_agreement():
    assert evidence_finding_key(BASE) == finding_identity_key(BASE)
    assert finding_identity_key(BASE) is not None


def test_versions_are_distinct():
    other = dict(BASE, package_version="12.0.0")
    assert finding_identity_key(BASE) != finding_identity_key(other)
    assert len(deduplicate_findings([BASE, other])) == 2


def test_manifests_are_distinct():
    other = dict(BASE, manifest="api/requirements.txt")
    assert finding_identity_key(BASE) != finding_identity_key(other)
    assert len(deduplicate_findings([BASE, other])) == 2


def test_exact_duplicate():
    assert len(deduplicate_findings([BASE, dict(BASE)])) == 1


@pytest.mark.parametrize("field", ["package_version", "manifest", "package", "rule"])
def test_missing_metadata(field):
    finding = dict(BASE)
    del finding[field]
    assert finding_identity_key(finding) is None
    assert evidence_finding_key(finding) is None


def test_unknown_manifest():
    finding = dict(BASE, manifest="unknown.txt")
    assert finding_identity_key(finding) is None
    assert evidence_finding_key(finding) is None


def test_no_premature_disposition():
    assert finding_context_digest(BASE) is None

"""The candidate and tagged producers share a builder but never a release authority."""
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
JOBS = yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text())["jobs"]
PACKAGE = (
    "Living-Proof-Labs/pypi-action/.github/actions/package-python@"
    "0b04d5f1df5ba15dd58831a35e4004f4e1dfe796"
)


def test_builders_use_the_reviewed_action_in_the_common_development_image():
    base = (ROOT / "Dockerfile").read_text().split("FROM ", 1)[1].split()[0]
    for name in ("package-candidate", "release-python"):
        job = JOBS[name]
        assert job["permissions"] == {"contents": "read"}
        assert job["container"]["image"] == base
        step, = [s for s in job["steps"] if s.get("uses") == PACKAGE]
        assert step["id"] == "package"
        inputs = {"out-dir": "dist", "smoke-import": "livingproof_common"}
        if name == "package-candidate":
            inputs["version"] = "${{ needs.version.outputs.pep440-version }}"
        assert step["with"] == inputs
        checkout = job["steps"][0]["with"]
        assert checkout["fetch-depth"] == 0 and checkout["fetch-tags"] is True
        assert checkout["persist-credentials"] is False
        ref = ("github.event.pull_request.head.sha || github.sha"
               if name == "package-candidate" else "needs.release.outputs.git-tag")
        assert checkout["ref"] == "${{ " + ref + " }}"


def test_matrix_verifies_the_exact_uploaded_candidate_after_a_skipped_forecast():
    job = JOBS["package-candidate"]
    assert "!cancelled()" in job["if"] and "needs.version.result == 'skipped'" in job["if"]
    for key in ("version", "wheel-name", "wheel-sha256"):
        assert job["outputs"][key] == "${{ steps.package.outputs." + key + " }}"
    upload = next(s for s in job["steps"] if s.get("id") == "upload")
    assert upload["with"]["path"] == "dist/"
    assert job["outputs"]["artifact-id"] == "${{ steps.upload.outputs.artifact-id }}"
    verify = JOBS["verify"]
    assert "needs.package-candidate.result == 'success'" in verify["if"]
    download = next(s for s in verify["steps"] if "download-artifact@" in s.get("uses", ""))
    assert download["with"]["artifact-ids"] == "${{ needs.package-candidate.outputs.artifact-id }}"
    assert "package-candidate" in JOBS["verification-gate"]["needs"]
    assert "package-candidate" not in JOBS["publish"]["needs"]

"""The candidate and tagged producers share a builder but never a release authority."""
import re
import subprocess
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
JOBS = yaml.safe_load((ROOT / ".github/workflows/verify.yml").read_text())["jobs"]
PACKAGE = "living-proof-labs/pypi-action/.github/actions/package-python"


def test_builders_use_the_same_immutable_package_action():
    pins = []
    for name in ("package-candidate", "release-python"):
        job = JOBS[name]
        assert job["permissions"] == {"contents": "read"}
        assert re.fullmatch(
            r"ghcr\.io/living-proof-labs/livingproof:[^@]+-development@sha256:[0-9a-f]{64}",
            job["container"]["image"],
        )
        matches = [
            step for step in job["steps"]
            if step.get("uses", "").partition("@")[0].lower() == PACKAGE
        ]
        assert len(matches) == 1, name
        step = matches[0]
        pin = step["uses"].partition("@")[2]
        assert re.fullmatch(r"[0-9a-fA-F]{40}", pin), name
        pins.append(pin.lower())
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
    assert pins[0] == pins[1]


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

def test_container_builds_trust_only_their_checkout_before_git_or_packaging(tmp_path):
    workspace = tmp_path / "checkout"
    workspace.mkdir()
    for name in ("package-candidate", "release-python"):
        steps = JOBS[name]["steps"]
        assert steps[0]["uses"].startswith("actions/checkout@")
        env_file = tmp_path / name
        subprocess.run(["bash", "-eu", "-c", steps[1]["run"]], check=True, cwd=workspace,
                       env={"GITHUB_ENV": str(env_file)})
        assert env_file.read_text().splitlines() == [
            "GIT_CONFIG_COUNT=1", "GIT_CONFIG_KEY_0=safe.directory",
            f"GIT_CONFIG_VALUE_0={workspace.resolve()}",
        ]

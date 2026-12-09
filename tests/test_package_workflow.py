"""The candidate and tagged producers share a builder but never a release authority."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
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
    real_git = shlex.quote(shutil.which("git"))
    git_bin = tmp_path / "bin"
    git_bin.mkdir()
    shim = git_bin / "git"
    # Exercise real Git's ownership check without needing chown on hosted CI.
    shim.write_text(f'#!/bin/sh\nexport GIT_TEST_ASSUME_DIFFERENT_OWNER=1\nexec {real_git} "$@"\n')
    shim.chmod(0o700)
    home = tmp_path / "original-home"
    home.mkdir()
    original_config = home / ".gitconfig"
    original_config.write_text("[user]\n    name = Existing config\n")
    runner_temp = tmp_path / "runner-temp"
    runner_temp.mkdir()
    workspace = tmp_path / "checkout"
    alternate = tmp_path / "unrelated"
    plain = {"PATH": os.environ["PATH"], "HOME": str(home), "XDG_CONFIG_HOME": str(home)}
    for checkout in (workspace, alternate):
        subprocess.run(["git", "init", "-q", str(checkout)], env=plain, check=True)
    subprocess.run(["git", "-c", "user.name=CI", "-c", "user.email=ci@example.com",
                    "-C", str(workspace), "commit", "--allow-empty", "-m", "Release"],
                   env=plain, check=True, capture_output=True)
    commit = subprocess.check_output(["git", "-C", str(workspace), "rev-parse", "HEAD"],
                                     env=plain, text=True).strip()
    subprocess.run(["git", "-C", str(workspace), "tag", "v1.2.3"], env=plain, check=True)

    def probe(env):
        cmd = ("import json, sys; from pathlib import Path; from livingproof_common "
               "import versioning; print(json.dumps(versioning.source_identity(Path(sys.argv[1]))))")
        return json.loads(subprocess.check_output(
            [sys.executable, "-c", cmd, str(workspace)], env=env, text=True))

    base = dict(plain, PATH=str(git_bin) + ":" + plain["PATH"],
                PYTHONPATH=str(ROOT / "src"), RUNNER_TEMP=str(runner_temp))
    # The old workaround let an outer Git command through but not the probe,
    # whose intentional GIT_* scrub must stay in effect.
    old = dict(base, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory",
               GIT_CONFIG_VALUE_0=str(workspace))
    assert subprocess.check_output(
        ["git", "-C", str(workspace), "rev-parse", "HEAD"], env=old, text=True).strip() == commit
    assert probe(old) is None

    for name in ("package-candidate", "release-python"):
        steps = JOBS[name]["steps"]
        assert steps[0]["uses"].startswith("actions/checkout@")
        assert steps[1]["run"] == "bash tools/setup_packaging_home.sh"
        env_file = tmp_path / name
        subprocess.run(["bash", str(ROOT / "tools/setup_packaging_home.sh")], check=True,
                       cwd=workspace, env=dict(base, GITHUB_ENV=str(env_file)))
        updates = dict(line.split("=", 1) for line in env_file.read_text().splitlines())
        job_home = Path(updates["HOME"])
        assert updates == {"HOME": str(job_home), "XDG_CONFIG_HOME": str(job_home / ".config")}
        assert job_home.parent == runner_temp and job_home.stat().st_mode & 0o777 == 0o700
        assert (job_home / ".gitconfig").stat().st_mode & 0o777 == 0o600
        fixed = dict(base, **updates, GIT_DIR=str(alternate / ".git"))
        actual = probe(fixed)
        assert (actual["commit"], actual["base_version"], actual["distance"],
                actual["state"], actual["history"]) == (commit, "1.2.3", 0, "clean", "tagged")
        assert subprocess.check_output(["git", "config", "--global", "--get-all", "safe.directory"],
                                       env=fixed, text=True).splitlines() == [str(workspace)]
        wrong = subprocess.run(["git", "-C", str(alternate), "rev-parse", "--show-toplevel"],
                               env=dict(base, **updates), text=True, capture_output=True)
        assert wrong.returncode and "dubious ownership" in wrong.stderr

    assert original_config.read_text() == "[user]\n    name = Existing config\n"


def test_tagged_artifact_is_validated_before_it_can_be_uploaded():
    steps = JOBS["release-python"]["steps"]
    verify = next(i for i, s in enumerate(steps)
                  if 'python tools/check_pypi_release.py --verify-build dist "$RELEASE_TAG" '
                     '"$GITHUB_SHA"' in s.get("run", ""))
    assert next(i for i, s in enumerate(steps) if s.get("id") == "package") < verify
    upload = next(i for i, s in enumerate(steps) if s.get("id") == "python-artifact")
    assert verify < upload
    assert not steps[verify].get("continue-on-error")

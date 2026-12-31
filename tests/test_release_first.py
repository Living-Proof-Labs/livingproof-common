# SPDX-License-Identifier: Apache-2.0
"""Release-first on main (#60): the push-path manual deploy uses only the release outputs.

collaboration-guidelines docs/releases.md L99-103: verification gates `release`,
`release` tags `main` first, and every job that builds, packages, or deploys a
versioned artifact on `main` depends on `release` and receives its `version`,
`git-tag`, and `commit` outputs. L174-180: no forecast on a normal main push;
pull requests and the workflow_dispatch replay still plan a version.
"""

import json
import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "verify.yml"
PUBLISHED_AT_THIS_COMMIT = (
    "needs.release.outputs.version != ''",
    "needs.release.outputs.git-tag == format('v{0}', needs.release.outputs.version)",
    "needs.release.outputs.commit == github.sha",
)


def jobs():
    return yaml.safe_load(WORKFLOW.read_text())["jobs"]


def needs(job):
    value = job.get("needs", [])
    return {value} if isinstance(value, str) else set(value)


def push_branch(condition):
    """The `github.event_name == 'push'` alternative of a deploy condition."""
    start = condition.index("(github.event_name == 'push'")
    return condition[start : condition.index("||", start)]


CANDIDATE = "/.github/workflows/semantic-release-candidate.yml@"


def forecast_jobs():
    return {name: job for name, job in jobs().items() if CANDIDATE in job.get("uses", "")}


def test_the_forecast_runs_only_for_pull_requests_and_replay_retries():
    found = forecast_jobs()
    assert found, "no semantic-release-candidate caller"
    for name, job in found.items():
        condition = job.get("if", "")
        assert condition, f"{name} has no if, so it runs on main pushes"
        assert "github.event_name == 'push'" not in condition, name
        assert "github.event_name == 'pull_request'" in condition, name
        assert "github.event_name == 'workflow_dispatch'" in condition, name


def test_the_gate_lets_a_main_push_skip_the_forecast():
    allowed = json.loads(jobs()["verification-gate"]["env"]["ALLOWED_SKIPS"])
    for name in forecast_jobs():
        assert name in allowed.get("push", []), name


def test_nothing_on_the_release_path_reads_the_forecast():
    all_jobs = jobs()
    for name in ("release", "publish"):
        text = json.dumps(all_jobs[name])
        for forecast in forecast_jobs():
            assert f"needs.{forecast}." not in text, (name, forecast)


def test_verification_gates_the_release_without_a_forecast():
    release = jobs()["release"]
    assert needs(release) == {"verify", "documentation"}
    assert release["if"] == (
        "!cancelled() && "
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "needs.verify.result == 'success' && needs.documentation.result == 'success'"
    )
    assert "needs.version" not in json.dumps(release)
    assert release["with"] == {"draft-release": True}


def test_publish_packages_only_the_release_at_this_commit():
    publish = jobs()["publish"]
    assert needs(publish) == {"release", "release-python", "debian"}
    assert "needs.release-python.result == 'success'" in publish["if"]
    assert "needs.debian.result" not in publish["if"]
    assert "needs.version" not in json.dumps(publish)
    assert "needs.release.outputs.draft-created == 'true'" in publish["if"]
    for term in PUBLISHED_AT_THIS_COMMIT:
        assert term in publish["if"]


def test_the_push_deploy_takes_its_identity_only_from_the_release():
    deploy = jobs()["deploy-documentation"]
    assert {"release", "publish"} <= needs(deploy)
    push = push_branch(deploy["if"])
    for term in PUBLISHED_AT_THIS_COMMIT + (
        "needs.release.result == 'success'",
        "needs.publish.result == 'success'",
        "needs.release.outputs.draft-created == 'true'",
    ):
        assert term in push
    assert "needs.version" not in push
    assert deploy["env"] == {
        "MANUAL_VERSION": "${{ github.event_name == 'push' && needs.release.outputs.version "
        "|| needs.version.outputs.semver-version }}",
        "MANUAL_WHEEL_VERSION": "${{ github.event_name == 'push' && needs.release.outputs.version "
        "|| needs.version.outputs.pep440-version }}",
        "MANUAL_RELEASE_TAG": "${{ github.event_name == 'push' && needs.release.outputs.git-tag "
        "|| inputs.release_tag }}",
    }


def test_the_replay_still_deploys_only_an_existing_tag_from_its_plan():
    deploy = jobs()["deploy-documentation"]
    replay = deploy["if"][deploy["if"].index("(github.event_name == 'workflow_dispatch'") :]
    for term in (
        "inputs.release_tag != ''",
        "needs.release.result == 'skipped'",
        "needs.publish.result == 'skipped'",
        "needs.documentation.outputs.manual-seal != ''",
        "needs.version.result == 'success'",
        "needs.version.outputs.commit == github.sha",
        "needs.version.outputs.run-id == github.run_id",
        "needs.version.outputs.run-attempt == github.run_attempt",
    ):
        assert term in replay


def test_the_deploy_steps_read_identity_only_through_the_release_bound_env():
    """Vera (#60, criterion 2): no deploy step reads the forecast directly; the wheel
    download and the production seal use only MANUAL_* (release outputs on a push), and
    the download still requires the exact immutable published tag at github.sha."""
    deploy = jobs()["deploy-documentation"]
    for step in deploy["steps"]:
        text = json.dumps(step)
        for forecast in forecast_jobs():
            assert f"needs.{forecast}." not in text, step.get("name", step.get("uses"))
    download = next(s for s in deploy["steps"] if "gh release download" in s.get("run", ""))
    for term in (
        'test "$MANUAL_WHEEL_VERSION" = "$MANUAL_VERSION"',
        'test "$MANUAL_RELEASE_TAG" = "v$MANUAL_VERSION"',
        'test "$(git rev-parse --verify "refs/tags/${MANUAL_RELEASE_TAG}^{commit}")" = "$GITHUB_SHA"',
        'info["immutable"] is True',
        "livingproof_common-${MANUAL_VERSION}-py3-none-any.whl",
    ):
        assert term in download["run"], term
    build_step = next(s for s in deploy["steps"] if s.get("id") == "build-manual")
    assert "build-manual@" in build_step["uses"]
    assert build_step["with"]["version"] == "${{ env.MANUAL_VERSION }}"
    assert build_step["with"]["release-tag"] == "${{ env.MANUAL_RELEASE_TAG }}"
    assert build_step["with"]["source-commit"] == "${{ github.sha }}"


STATUS_FUNCTIONS = ("!cancelled()", "always()", "failure()")


def ancestors(all_jobs, name, seen=None):
    seen = set() if seen is None else seen
    for parent in needs(all_jobs[name]):
        if parent not in seen:
            seen.add(parent)
            ancestors(all_jobs, parent, seen)
    return seen


def test_jobs_downstream_of_a_skippable_job_carry_a_status_function():
    # A job whose `if` has no status function gets an implicit success(), which is
    # false when any ancestor was skipped. With `version` skipped on a main push, that
    # silently skipped release, publish and deploy (run 46416152957, #60).
    all_jobs = jobs()
    for name, job in all_jobs.items():
        skippable = sorted(a for a in ancestors(all_jobs, name) if "if" in all_jobs[a])
        if not skippable:
            continue
        condition = str(job.get("if", ""))
        assert any(fn in condition for fn in STATUS_FUNCTIONS), (name, skippable)


def test_the_release_path_still_stops_after_a_real_failure():
    all_jobs = jobs()
    assert "needs.verify.result == 'success'" in all_jobs["release"]["if"]
    assert "needs.documentation.result == 'success'" in all_jobs["release"]["if"]
    assert "needs.release.result == 'success'" in all_jobs["publish"]["if"]


def test_manual_and_pr_preview_workflows_share_an_immutable_publisher_pin():
    publisher = "Living-Proof-Labs/living-proof-labs.github.io/.github/actions/"
    workflows = WORKFLOW.parent
    manual = yaml.safe_load((workflows / "manual.yml").read_text())
    preview_builder = manual["jobs"]["manual"]["steps"][-1]["uses"]
    prefix = f"{publisher}build-manual@"
    assert preview_builder.startswith(prefix)
    pin = preview_builder.removeprefix(prefix)
    assert re.fullmatch(r"[0-9a-f]{40}", pin)

    deploy = jobs()["deploy-documentation"]
    build_step = next(s for s in deploy["steps"] if s.get("id") == "build-manual")
    assert build_step["uses"] == f"{publisher}build-manual@{pin}"
    assemble = next(s for s in deploy["steps"] if s.get("id") == "assemble")
    assert assemble["uses"] == f"{publisher}publish-pr-previews@{pin}"
    assert not any("upload-pages-artifact@" in s.get("uses", "") for s in deploy["steps"])
    assert "steps.assemble.outputs.published == 'true'" in deploy["steps"][-1]["if"]

    previews = yaml.safe_load((workflows / "manual-previews.yml").read_text())
    preview_steps = previews["jobs"]["deploy-docs"]["steps"]
    rel = next(s for s in preview_steps if s.get("id") == "release")
    assert rel["uses"] == f"{publisher}resolve-latest-release@{pin}"
    prev_assemble = next(s for s in preview_steps if s.get("id") == "assemble")
    assert prev_assemble["uses"] == f"{publisher}publish-pr-previews@{pin}"
    assert prev_assemble["with"]["main-dir"] == "artifacts/manual/html"
    assert "release-workflow" not in prev_assemble["with"]
    assert not any("upload-pages-artifact@" in s.get("uses", "") for s in preview_steps)
    assert "steps.assemble.outputs.published == 'true'" in preview_steps[-1]["if"]

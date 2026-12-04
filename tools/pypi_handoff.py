# SPDX-License-Identifier: Apache-2.0
"""Bind the sender and receiver to an exact completed Common GitHub release run."""

import argparse
import json
import os
import re
import subprocess

REPO = "Living-Proof-Labs/livingproof-common"
VERIFY = ".github/workflows/verify.yml"
RELAY = ".github/workflows/dispatch-pypi.yml"
STABLE = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
LAST_PRE_AUTOMATION = (1, 0, 53)
# Exact names of the Verify jobs that build and publish a release, as GitHub reports them for a
# real run (the release job is a reusable-workflow call, so its name is "release / release").
# dispatch-pypi.yml passes the same list as the sender's required-jobs input.
RELEASE_JOB = "release / release"
PUBLISH_JOB = "publish"
REQUIRED_JOBS = (RELEASE_JOB, PUBLISH_JOB)
# A Verify run may be red because of an unrelated job such as the docs deploy.
# Cancelled and skipped runs never qualify.
VERIFY_CONCLUSIONS = {"success", "failure"}
PUBLIC_ASSETS = "Attach all assets, publish draft release, and verify public downloads"
SHA = re.compile(r"[0-9a-f]{40}")
RUN = re.compile(r"[1-9][0-9]{0,19}")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def eligible(tag):
    if len(tag) > 64:
        return False
    match = STABLE.fullmatch(tag)
    return bool(match and tuple(map(int, match.groups())) > LAST_PRE_AUTOMATION)


def api(path):
    return json.loads(
        subprocess.check_output(["gh", "api", f"repos/{REPO}/{path}"], text=True, timeout=30)
    )


def git(*args):
    return subprocess.check_output(["git", *args], text=True, timeout=30).strip()


def trusted_run(run, run_id, repo_id, path, event):
    require(
        str(run.get("id")) == run_id
        and run.get("path") == path
        and run.get("event") == event
        and run.get("head_branch") == "main"
        and run.get("head_repository", {}).get("full_name") == REPO
        and str(run.get("head_repository", {}).get("id")) == repo_id,
        "Expected the exact first-party main workflow run",
    )


def named_job(jobs, name, run_id, attempt, sha):
    """The one completed job called name, or None when the run has none."""
    matches = [job for job in jobs if job.get("name") == name]
    require(
        len(matches) <= 1 and all(job.get("status") == "completed" for job in matches),
        f"Expected at most one completed GitHub {name} job",
    )
    if not matches:
        return None
    job = matches[0]
    if job.get("conclusion") == "skipped":
        return job
    require(job.get("conclusion") == "success", f"GitHub {name} job did not succeed")
    require(
        str(job.get("run_id")) == run_id
        and str(job.get("run_attempt")) == attempt
        and job.get("head_sha") == sha,
        f"GitHub {name} job does not belong to the exact release attempt",
    )
    return job


def verify_publisher(run_id, attempt, sha, repo_id, request=api):
    """True when the exact Verify attempt built and published the release.

    The attempt may have concluded failure because an unrelated job failed. What counts is that
    each job in REQUIRED_JOBS succeeded exactly once in that attempt for that source. False means
    the attempt did not publish a release (its publish job was skipped).
    """
    require(
        RUN.fullmatch(run_id) and RUN.fullmatch(attempt) and SHA.fullmatch(sha),
        "Invalid release run, attempt or source",
    )
    path = f"actions/runs/{run_id}/attempts/{attempt}"
    run = request(path)
    trusted_run(run, run_id, repo_id, VERIFY, "push")
    require(
        str(run.get("run_attempt")) == attempt
        and run.get("head_sha") == sha
        and run.get("status") == "completed"
        and run.get("conclusion") in VERIFY_CONCLUSIONS,
        "The exact Common verification attempt must have completed at the release source "
        "(success or failure, never cancelled or skipped)",
    )
    evidence = request(f"{path}/jobs?per_page=100")
    jobs = evidence["jobs"]
    require(evidence["total_count"] == len(jobs), "Incomplete workflow job response")
    publisher = named_job(jobs, PUBLISH_JOB, run_id, attempt, sha)
    require(publisher is not None, "Expected exactly one completed GitHub publish job")
    if publisher.get("conclusion") == "skipped":
        return False
    builder = named_job(jobs, RELEASE_JOB, run_id, attempt, sha)
    require(
        builder is not None and builder.get("conclusion") == "success",
        "The GitHub release job did not succeed in the exact release attempt",
    )
    assets = [step for step in publisher["steps"] if step.get("name") == PUBLIC_ASSETS]
    require(
        len(assets) == 1 and assets[0].get("status") == "completed"
        and assets[0].get("conclusion") == "success",
        "The exact GitHub publish job did not verify public release assets",
    )
    return True


def resolve_tag(sha, command=git):
    command("merge-base", "--is-ancestor", sha, "HEAD")
    choices = [
        tag
        for tag in command("tag", "--points-at", sha).splitlines()
        if STABLE.fullmatch(tag) and len(tag) <= 64 and tag != "v0.0.0"
    ]
    require(len(choices) == 1, "Expected one stable release tag at the verified source")
    tag = choices[0]
    require(
        command("rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}") == sha,
        "Release tag points to a different source",
    )
    return tag


def source_enrolled(sha, command=git):
    # A pre-enrollment main run can finish after this receiver reaches main.
    # Only release sources that already carried the relay may trigger publication.
    return command("ls-tree", "--name-only", sha, "--", RELAY) == RELAY


def discover(run_id, attempt, sha, repo_id, request=api, command=git):
    if not verify_publisher(run_id, attempt, sha, repo_id, request):
        return ""
    tag = resolve_tag(sha, command)
    return tag if eligible(tag) and source_enrolled(sha, command) else ""


def authenticate(relay_id, tag, sha, repo_id, request=api, command=git):
    require(
        RUN.fullmatch(relay_id)
        and SHA.fullmatch(sha)
        and eligible(tag),
        "Invalid published release identity",
    )
    relay = request(f"actions/runs/{relay_id}")
    trusted_run(relay, relay_id, repo_id, RELAY, "workflow_run")
    matched = re.fullmatch(
        rf"Common PyPI handoff @ {sha} "
        rf"\(release verification ({RUN.pattern}) attempt ({RUN.pattern})\)",
        relay.get("display_title", ""),
    )
    require(matched, "Dispatch does not name the same source, verification run and attempt")
    # The dispatch job itself might still be returning the GitHub receipt.
    # Independently require the original producer attempt's completion and its named jobs.
    require(
        verify_publisher(matched[1], matched[2], sha, repo_id, request),
        "GitHub publication was skipped for the claimed release",
    )
    require(resolve_tag(sha, command) == tag, "Dispatch names the wrong release tag")
    require(source_enrolled(sha, command), "Release source predates the automatic PyPI relay")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("discover", "authenticate"))
    args = parser.parse_args()
    repo_id = os.environ["GITHUB_REPOSITORY_ID"]
    sha = os.environ["SOURCE_SHA"]
    try:
        require(
            os.environ.get("GITHUB_REPOSITORY") == REPO and RUN.fullmatch(repo_id),
            "Expected Common repository identity",
        )
        if args.operation == "discover":
            tag = discover(
                os.environ["VERIFY_RUN_ID"], os.environ["VERIFY_RUN_ATTEMPT"], sha, repo_id
            )
            if tag:
                with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                    output.write(f"tag={tag}\n")
            else:
                print("The completed Common verification did not create an eligible release.")
        else:
            authenticate(os.environ["RELEASE_RUN_ID"], os.environ["TAG"], sha, repo_id)
    except (ValueError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc


if __name__ == "__main__":
    main()

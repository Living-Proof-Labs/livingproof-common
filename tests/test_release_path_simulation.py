# SPDX-License-Identifier: Apache-2.0
"""Part of #60: simulate GitHub's job `if` evaluation for verify.yml, event by event.

Run 46416152957 (a31c042) skipped `release`, `publish` and `deploy-documentation` after
`verify` and `documentation` passed, because `version` is skipped on a main push and an
`if` with no status function gets an implicit `success()` over every ancestor. Reading the
`if` text cannot show that, so these tests evaluate each job's condition the way the runner
does: an absent `if`, or one with no status function, is `success() && (...)`, and
`success()` needs every transitive ancestor to have succeeded.
"""

import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "verify.yml"
SHA = "a" * 40
STATUS = re.compile(r"\b(success|failure|always|cancelled)\(\)")
TOKEN = re.compile(r"\s*(\(|\)|!=|==|!|&&|\|\||,|'(?:[^']|'')*'|[A-Za-z_][\w.\-]*)")


def evaluate(expression, lookup, functions):
    tokens = []
    position = 0
    while position < len(expression.strip()):
        match = TOKEN.match(expression, position)
        assert match, expression[position:]
        tokens.append(match.group(1))
        position = match.end()
        if not expression[position:].strip():
            break
    index = 0

    def peek():
        return tokens[index] if index < len(tokens) else None

    def take(expected=None):
        nonlocal index
        token = tokens[index]
        assert expected is None or token == expected, (token, expected)
        index += 1
        return token

    def primary():
        token = take()
        if token == "(":
            value = either()
            take(")")
            return value
        if token == "!":
            return not truthy(primary())
        if token.startswith("'"):
            return token[1:-1].replace("''", "'")
        if peek() == "(":
            take("(")
            args = []
            while peek() != ")":
                args.append(either())
                if peek() == ",":
                    take(",")
            take(")")
            return functions[token](*args)
        return lookup(token)

    def comparison():
        left = primary()
        while peek() in ("==", "!="):
            operator = take()
            right = primary()
            equal = str(left).lower() == str(right).lower()
            left = equal if operator == "==" else not equal
        return left

    def both():
        left = comparison()
        while peek() == "&&":
            take()
            right = comparison()
            left = right if truthy(left) else left
        return left

    def either():
        left = both()
        while peek() == "||":
            take()
            right = both()
            left = left if truthy(left) else right
        return left

    value = either()
    assert index == len(tokens), tokens[index:]
    return value


def truthy(value):
    return value not in (None, "", False, 0)


def simulate(event, failing=(), workflow=None):
    """Return each job's result for one run; jobs in `failing` fail when they run."""
    jobs = yaml.safe_load((workflow or WORKFLOW).read_text())["jobs"]
    github = {
        "event_name": event,
        "ref": "refs/heads/main" if event in ("push", "workflow_dispatch") else "refs/pull/1/merge",
        "base_ref": "main" if event == "pull_request" else "",
        "sha": SHA,
        "run_id": "7",
        "run_attempt": "1",
    }
    inputs = {"release_tag": "v1.0.51" if event == "workflow_dispatch" else ""}
    results, outputs = {}, {}

    def needs_of(name):
        value = jobs[name].get("needs", [])
        return [value] if isinstance(value, str) else list(value)

    def ancestors(name):
        found = set()
        for parent in needs_of(name):
            found |= {parent} | ancestors(parent)
        return found

    def run(name):
        if name in results:
            return
        for parent in needs_of(name):
            run(parent)
        up = [results[a] for a in ancestors(name)]

        def lookup(path):
            head, _, rest = path.partition(".")
            if head == "github":
                return github[rest]
            if head == "inputs":
                return inputs[rest]
            job, _, rest = rest.partition(".")
            assert job in needs_of(name), (name, path)
            if rest == "result":
                return results[job]
            return outputs.get(job, {}).get(rest.removeprefix("outputs."), "")

        functions = {
            "success": lambda: all(r == "success" for r in up),
            "failure": lambda: any(r == "failure" for r in up),
            "always": lambda: True,
            "cancelled": lambda: False,
            "format": lambda text, *args: text.format(*args),
        }
        condition = str(jobs[name].get("if", "")).strip()
        condition = condition.removeprefix("${{").removesuffix("}}").strip()
        if not STATUS.search(condition):
            condition = f"success() && ({condition})" if condition else "success()"
        if not truthy(evaluate(condition, lookup, functions)):
            results[name] = "skipped"
            return
        results[name] = "failure" if name in failing else "success"
        if results[name] != "success":
            return
        if name == "version":
            plan = {"commit": SHA, "run-id": "7", "run-attempt": "1"}
            plan |= {k: "1.0.51" for k in ("version", "semver-version", "pep440-version")}
            outputs[name] = plan | {"git-tag": "v1.0.51"}
        if name == "documentation" and results.get("version") == "success":
            outputs[name] = {"manual-seal": "f" * 64}
        if name == "release-python":
            outputs[name] = {"artifact-id": "2468", "attempt": github["run_attempt"]}
        if name == "release":
            outputs[name] = {
                "draft-created": "true",
                "version": "1.0.51",
                "git-tag": "v1.0.51",
                "commit": SHA,
            }

    for name in jobs:
        run(name)
    return results


RELEASE_PATH = ("release", "publish", "deploy-documentation")


def path(results):
    return {name: results[name] for name in RELEASE_PATH}


def test_a_green_main_push_releases_publishes_and_deploys_without_the_forecast():
    results = simulate("push")
    assert results["version"] == "skipped"
    assert path(results) == dict.fromkeys(RELEASE_PATH, "success")
    assert results["verification-gate"] == "success"


def test_a_real_failure_upstream_stops_everything_after_it():
    for failing, stopped in (
        ("verify", RELEASE_PATH),
        ("documentation", RELEASE_PATH),
        ("release", RELEASE_PATH[1:]),
        ("release-python", RELEASE_PATH[1:]),
        ("publish", RELEASE_PATH[2:]),
    ):
        results = simulate("push", failing=(failing,))
        assert results[failing] == "failure", failing
        for name in stopped:
            assert results[name] in ("skipped", "failure"), (failing, name, results[name])
            if name != failing:
                assert results[name] == "skipped", (failing, name)


def test_debian_failure_cannot_stop_required_python_publication_or_docs():
    results = simulate("push", failing=("debian",))
    assert results["debian"] == "failure"
    assert path(results) == dict.fromkeys(RELEASE_PATH, "success")
    assert results["verification-gate"] == "success"
    assert yaml.safe_load(WORKFLOW.read_text())["jobs"]["debian"]["continue-on-error"] is True


def test_clean_python_smoke_failure_cannot_stop_required_publication_or_gate():
    results = simulate("push", failing=("smoke-python",))
    assert results["smoke-python"] == "failure"
    assert path(results) == dict.fromkeys(RELEASE_PATH, "success")
    assert results["verification-gate"] == "success"
    assert (
        yaml.safe_load(WORKFLOW.read_text())["jobs"]["smoke-python"]["continue-on-error"] is True
    )


def test_pull_requests_and_the_merge_queue_never_release_or_deploy():
    for event in ("pull_request", "merge_group"):
        results = simulate(event)
        assert path(results) == dict.fromkeys(RELEASE_PATH, "skipped"), event
        assert results["verification-gate"] == "success", event


def test_the_replay_deploys_without_writing_a_release():
    results = simulate("workflow_dispatch")
    assert results["version"] == "success"
    assert path(results) == {
        "release": "skipped",
        "publish": "skipped",
        "deploy-documentation": "success",
    }


def test_the_simulation_reproduces_the_a31c042_skip_cascade(tmp_path):
    """The pre-fix conditions (run 46416152957) must skip the release path here too."""
    jobs = yaml.safe_load(WORKFLOW.read_text())
    for name in ("release", "publish"):
        condition = jobs["jobs"][name]["if"]
        assert condition.startswith("!cancelled() && "), name
        jobs["jobs"][name]["if"] = condition.removeprefix("!cancelled() && ")
    old = tmp_path / "verify.yml"
    old.write_text(yaml.safe_dump(jobs, sort_keys=False))
    results = simulate("push", workflow=old)
    assert results["verify"] == results["documentation"] == "success"
    assert path(results) == dict.fromkeys(RELEASE_PATH, "skipped")

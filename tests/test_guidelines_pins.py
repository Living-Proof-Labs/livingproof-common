# SPDX-License-Identifier: Apache-2.0
"""Keep the legacy release suite coherent and the Renovate preset independent.

Guidelines v9.22.0 removed both reusable release workflows. Test the legacy
release interface independently from the Roots preset.
LIVINGPROOF_NETWORK=1 also compares interfaces with the pinned release.
"""

from __future__ import annotations

import json
import os
import re
import urllib.request
from pathlib import Path

import pytest

REPO = "Living-Proof-Labs/collaboration-guidelines"
TAG = r"v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)"
USES = re.compile(
    rf"^\s+uses:\s*{re.escape(REPO)}/\.github/workflows/"
    rf"(?P<file>[\w.-]+\.ya?ml)@(?P<ref>\S+)\s*$",
    re.MULTILINE,
)
SAME_REPO = re.compile(rf"^(?:(?:github|local)>)?{re.escape(REPO)}(?=[:#]|//|$)", re.I)
PRESET = re.compile(rf"github>{re.escape(REPO)}:renovate-batching/roots#(?P<ref>{TAG})")
PUBLISH_ACTION = re.compile(
    rf"^[ \t]+(?:- )?uses:[ \t]*{re.escape(REPO)}/\.github/actions/"
    rf"publish-draft-release@(?P<ref>\S+)\s*$",
    re.MULTILINE,
)
LEGACY_FIRST_UNAVAILABLE = (9, 22, 0)
LEGACY_MAX_VERSION = "<" + ".".join(map(str, LEGACY_FIRST_UNAVAILABLE))
SHARED_RELEASE_INPUTS = {"dry-run", "draft-release", "expected-version", "expected-commit"}
SHARED_RELEASE_OUTPUTS = {
    "draft-created",
    "published",
    "version",
    "git-tag",
    "commit",
    "release-url",
}
CANDIDATE_INPUTS = {"replay-tag"}
CANDIDATE_OUTPUTS = {
    "semver-version",
    "pep440-version",
    "debian-version",
    "version",
    "git-tag",
    "commit",
    "run-id",
    "run-attempt",
}
INTERFACES = {
    "semantic-release.yml": (SHARED_RELEASE_INPUTS, SHARED_RELEASE_OUTPUTS, "write"),
    "semantic-release-candidate.yml": (CANDIDATE_INPUTS, CANDIDATE_OUTPUTS, "read"),
}


def _root() -> Path:
    here = Path(__file__).resolve().parent
    for candidate in (here, *here.parents):
        if (candidate / "renovate.json").is_file():
            return candidate
    raise AssertionError("could not find the repository root (renovate.json)")


ROOT = _root()


def workflow_path() -> Path | None:
    for name in (".github/workflows/verify.yml", ".github/workflows/release.yml"):
        path = ROOT / name
        if path.is_file() and USES.search(path.read_text()):
            return path
    return None


def guideline_calls(text: str | None = None) -> dict[str, re.Match[str]]:
    path = workflow_path()
    if text is None:
        if path is None:
            return {}
        text = path.read_text()
    calls: dict[str, re.Match[str]] = {}
    for match in USES.finditer(text):
        headers = re.findall(r"^  ([A-Za-z0-9_-]+):\s*$", text[: match.start()], re.MULTILINE)
        assert headers, "expected a job name above the guidelines workflow call"
        calls[headers[-1]] = match
    return calls


def preset_ref(config: dict | None = None) -> str:
    if config is None:
        config = json.loads((ROOT / "renovate.json").read_text())
    refs = [ref for ref in config.get("extends", []) if SAME_REPO.match(ref)]
    assert len(refs) == 1, "expected exactly one Guidelines preset"
    match = PRESET.fullmatch(refs[0])
    assert match, "expected Roots preset at a stable Guidelines tag"
    return match.group("ref")


def release_ref(text: str | None = None) -> str:
    if text is None:
        text = (ROOT / ".github/workflows/verify.yml").read_text()
    calls = guideline_calls(text)
    assert set(calls) == {"version", "release"}
    assert len(list(USES.finditer(text))) == 2
    assert {m.group("file") for m in calls.values()} == set(INTERFACES)
    publishers = list(PUBLISH_ACTION.finditer(text))
    assert len(publishers) == 1, "expected exactly one legacy publish-draft-release action"
    (publisher,) = publishers
    refs = {m.group("ref") for m in (*calls.values(), publisher)}
    assert len(refs) == 1, "the legacy release workflow suite must use one pinned tag"
    (ref,) = refs
    assert re.fullmatch(TAG, ref), "expected stable Guidelines v9 before v9.22.0"
    version = tuple(map(int, ref[1:].split(".")))
    assert (9, 0, 0) <= version < LEGACY_FIRST_UNAVAILABLE, (
        "expected stable Guidelines v9 before v9.22.0"
    )
    return ref


def _job_block(text: str, job: str) -> str:
    match = re.search(rf"^  {re.escape(job)}:\n", text, re.MULTILINE)
    assert match, f"job {job} not found"
    start = match.start()
    end = len(text)
    for later in re.finditer(r"^  [A-Za-z0-9_-]+:\s*$", text[match.end() :], re.MULTILINE):
        end = match.end() + later.start()
        break
    return text[start:end]


def _mapping(block: str, key: str, indent: int = 4) -> dict[str, str]:
    pad = " " * indent
    inner = " " * (indent + 2)
    found = re.search(rf"^{pad}{re.escape(key)}:\n((?:{inner}.*\n)*)", block, re.MULTILINE)
    if not found:
        return {}
    return dict(re.findall(rf"^{inner}([A-Za-z0-9_-]+):\s*(\S+)", found.group(1), re.MULTILINE))


def _workflow_call_keys(shared: str, section: str) -> set[str]:
    call = re.search(r"^  workflow_call:\n((?:    .*\n)+)", shared, re.MULTILINE)
    assert call, "expected a workflow_call interface"
    body = call.group(1)
    found = re.search(rf"^    {re.escape(section)}:\n((?:      .*\n)+)", body, re.MULTILINE)
    if not found:
        return set()
    return set(re.findall(r"^      ([A-Za-z0-9_-]+):", found.group(1), re.MULTILINE))


def test_release_suite_and_renovate_preset_can_use_independent_pins():
    assert preset_ref() != release_ref()
    known = f"github>{REPO}:renovate-batching/roots#v10.0.11"
    assert preset_ref({"extends": [known]}) == "v10.0.11"
    for invalid in (
        known.replace("roots", "consumers"),
        known.replace("v10.0.11", "main"),
        known.replace("v10.0.11", "v010.0.11"),
        known + "\n",
    ):
        with pytest.raises(AssertionError, match="expected Roots preset"):
            preset_ref({"extends": [invalid]})
    alias = f"github>{REPO.lower()}//renovate-preset#v9.21.4"
    for refs in ([known, known], [known, alias]):
        with pytest.raises(AssertionError, match="exactly one"):
            preset_ref({"extends": refs})


def test_renovate_only_limits_legacy_workflow_and_action_updates():
    config = json.loads((ROOT / "renovate.json").read_text())
    (rule,) = config["packageRules"]
    assert {key: value for key, value in rule.items() if key != "description"} == {
        "matchManagers": ["github-actions"],
        "matchPackageNames": [REPO],
        "matchFileNames": [".github/workflows/verify.yml"],
        "allowedVersions": LEGACY_MAX_VERSION,
    }


def test_legacy_release_suite_rejects_partial_and_incompatible_upgrades():
    text = (ROOT / ".github/workflows/verify.yml").read_text()
    ref = release_ref(text)
    outdated = text.replace(f"@{ref}", "@v10.0.11", 1)
    with pytest.raises(AssertionError, match="one pinned tag"):
        release_ref(outdated)
    companion = PUBLISH_ACTION.sub(lambda m: m.group(0).replace(f"@{ref}", "@v9.21.3"), text)
    with pytest.raises(AssertionError, match="one pinned tag"):
        release_ref(companion)


@pytest.mark.parametrize(
    ("ref", "supported"), [("v9.21.5", True), ("v9.22.0", False), ("v10.0.11", False)]
)
def test_legacy_release_suite_version_boundary(ref, supported):
    text = (ROOT / ".github/workflows/verify.yml").read_text()
    moved = text.replace(f"@{release_ref(text)}", f"@{ref}")
    if supported:
        assert release_ref(moved) == ref
    else:
        with pytest.raises(AssertionError, match=r"before v9\.22\.0"):
            release_ref(moved)


@pytest.mark.skipif(
    workflow_path() is None, reason="this repository has no guidelines workflow call"
)
def test_release_call_uses_only_the_shared_interface():
    path = workflow_path()
    text = path.read_text()
    calls = guideline_calls(text)
    assert calls, "expected a job that uses the shared semantic-release workflow"
    for name, match in calls.items():
        inputs, outputs, scope = INTERFACES[match.group("file")]
        block = _job_block(text, name)
        assert set(_mapping(block, "with")) <= inputs
        assert _mapping(block, "permissions") == {"contents": scope}
        used = set(re.findall(rf"needs\.{re.escape(name)}\.outputs\.([\w-]+)", text))
        assert used <= outputs, sorted(used - outputs)


@pytest.mark.skipif(
    workflow_path() is None, reason="this repository has no guidelines workflow call"
)
def test_an_unknown_release_output_is_reported():
    text = workflow_path().read_text()
    mutated = (
        text + "\n# needs.release.outputs.tag\n"
        if "needs.release.outputs" in text
        else text.replace(
            "permissions:", "needs.release.outputs.tag: placeholder\n  permissions:", 1
        )
    )
    found = set(re.findall(r"needs\.release\.outputs\.([\w-]+)", mutated))
    assert "tag" in found
    assert found - SHARED_RELEASE_OUTPUTS >= {"tag"}


@pytest.mark.skipif(not os.environ.get("LIVINGPROOF_NETWORK"), reason="set LIVINGPROOF_NETWORK=1")
@pytest.mark.skipif(
    workflow_path() is None, reason="this repository has no guidelines workflow call"
)
def test_recorded_interface_matches_the_pinned_shared_workflow():
    ref = release_ref()
    for filename, (inputs, outputs, _scope) in INTERFACES.items():
        url = f"https://raw.githubusercontent.com/{REPO}/{ref}/.github/workflows/{filename}"
        with urllib.request.urlopen(url, timeout=30) as response:
            shared = response.read().decode()
        assert _workflow_call_keys(shared, "inputs") == inputs
        assert _workflow_call_keys(shared, "outputs") == outputs

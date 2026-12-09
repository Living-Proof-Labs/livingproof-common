"""Verify that optional Debian evidence cannot taint mandatory release artifacts."""

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/verify.yml"
VERSION = "1.0.56"
WHEEL = f"livingproof_common-{VERSION}-py3-none-any.whl"
SOURCE = f"livingproof_common-{VERSION}.tar.gz"
DEBIAN = f"python3-livingproof-common_{VERSION}_all.deb"


def write_manifest(directory, files):
    (directory / "SHA256SUMS").write_text("".join(
        f"{hashlib.sha256((directory / name).read_bytes()).hexdigest()}  {name}\n"
        for name in sorted(files)
    ))


def manifest_names(directory):
    return {line.split("  ", 1)[1]
            for line in (directory / "SHA256SUMS").read_text().splitlines()}


@pytest.mark.parametrize("outcome", ["failed-after-seal", "damaged", "absent", "healthy"])
def test_final_asset_receipt_uses_result_and_bytes_not_optional_workspace(tmp_path, outcome):
    dist = tmp_path / "dist"
    debian = tmp_path / "artifacts" / "release-debian"
    for directory in (dist, debian):
        directory.mkdir(parents=True)
        for name in (WHEEL, SOURCE):
            (directory / name).write_text(name)
    write_manifest(dist, (WHEEL, SOURCE))
    published_before = (dist / "SHA256SUMS").read_bytes()
    candidate = debian / DEBIAN
    if outcome != "absent":
        candidate.write_bytes(b"verified Debian")
        write_manifest(debian, (WHEEL, SOURCE, DEBIAN))
    digest = hashlib.sha256(b"verified Debian").hexdigest()
    if outcome == "damaged":
        candidate.write_bytes(b"damaged after receipt")
    output = tmp_path / "outputs"
    env = {**os.environ, "VERSION": VERSION, "GITHUB_OUTPUT": str(output),
           "DEBIAN_SHA256": digest if outcome in ("healthy", "damaged") else ""}
    subprocess.run([sys.executable, str(ROOT / "tools/package.py"), "release-assets"],
                   cwd=tmp_path, env=env, check=True)
    if outcome == "healthy":
        assert (dist / DEBIAN).read_bytes() == candidate.read_bytes()
        assert manifest_names(dist) == {WHEEL, SOURCE, DEBIAN}
        assert output.read_text() == f"debian=dist/{DEBIAN}\n"
    else:
        assert output.read_text() == "debian=\n"
        assert (dist / "SHA256SUMS").read_bytes() == published_before
        assert not (dist / DEBIAN).exists()


def test_stale_draft_debian_cannot_be_selected_by_publish():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    publish = next(step for step in jobs["publish"]["steps"] if
                   "publish-draft-release@" in step.get("uses", ""))
    # The pinned shared strict implementation rejects existing remote assets
    # outside the exact declared set before it uploads or makes a draft public.
    assert publish["with"]["asset-policy"] == "strict"
    assert "dist/*.deb" not in publish["with"]["assets"]
    assert publish["with"]["assets"].splitlines()[-1] == "${{ steps.release-assets.outputs.debian }}"
    prepare = next(step for step in jobs["publish"]["steps"] if step.get("id") == "release-assets")
    assert "steps.debian-download.outcome == 'success'" in prepare["env"]["DEBIAN_SHA256"]
    assert "needs.debian.result" not in jobs["publish"]["if"]


def test_debian_wall_clock_is_independent_of_required_verification():
    jobs = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    optional = jobs["debian"]
    assert optional["continue-on-error"] is True
    assert optional["timeout-minutes"] < jobs["verify"]["timeout-minutes"]
    assert "debian" not in jobs["verification-gate"]["needs"]
    assert "debian" not in jobs["release"]["needs"]
    for job in ("verify", "release-python"):
        assert all("task smoke:debian" not in step.get("run", "") for step in jobs[job]["steps"])
    build = next(step for step in optional["steps"] if step.get("id") == "debian-smoke")
    assert "timeout --kill-after=10s 10m" in build["run"]
    assert build["run"].index("task smoke:debian") < build["run"].index("sha256=")
    upload = next(step for step in optional["steps"] if step.get("id") == "debian-artifact")
    assert upload["if"] == "steps.debian-smoke.outcome == 'success'"


def test_debian_consumes_the_selected_python_build_version():
    job = yaml.safe_load(WORKFLOW.read_text())["jobs"]["debian"]
    assert "package-candidate" in job["needs"]
    assert job["env"]["VERSION"] == (
        "${{ github.event_name == 'push' && needs.release.outputs.version "
        "|| needs.package-candidate.outputs.version }}"
    )


def test_forecast_version_is_accepted_only_for_debian_modes(tmp_path):
    import zipfile

    version = "1.1.3.dev3170000000004840479030900000000000000000001"
    dist = tmp_path / "dist"
    dist.mkdir()
    wheel = dist / f"livingproof_common-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(f"livingproof_common-{version}.dist-info/METADATA", "Name: livingproof-common")
    (tmp_path / "LICENSE").write_text("test")
    (dist / f"livingproof_common-{version}.tar.gz").touch()
    env = {**os.environ, "VERSION": version}
    command = [sys.executable, str(ROOT / "tools/package.py")]
    for mode in ("debian", "include-debian"):
        subprocess.run([*command, mode], cwd=tmp_path, env=env, check=True)
    deb = dist / f"python3-livingproof-common_{version}_all.deb"
    assert subprocess.check_output(["dpkg-deb", "-f", deb, "Version"], text=True).strip() == version
    assert deb.name in manifest_names(dist)
    for mode in ("python", "release-assets"):
        result = subprocess.run([*command, mode], cwd=tmp_path, env=env, capture_output=True)
        assert result.returncode and b"Unexpected VERSION" in result.stderr


def test_debian_smoke_uses_exact_candidate_version(tmp_path):
    docker = tmp_path / "docker"
    docker.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" >> calls\n")
    docker.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "VERSION": VERSION}
    subprocess.run(["sh", str(ROOT / "tools/smoke.sh"), "debian"], cwd=tmp_path, env=env, check=True)
    assert (tmp_path / "calls").read_text().splitlines().count(f"/packages/{DEBIAN}") == 2


@pytest.mark.skipif(
    os.environ.get("LIVINGPROOF_NETWORK") != "1",
    reason="set LIVINGPROOF_NETWORK=1 to exercise the pinned shared publisher implementation",
)
def test_pinned_strict_publisher_refuses_dirty_draft_before_any_write(tmp_path):
    from urllib.request import urlopen

    shared_commit = "03e25e8967c9c9ba482cc2742040348988081bca"
    relative = ".github/actions/publish-draft-release/publish.mjs"
    url = (
        "https://raw.githubusercontent.com/Living-Proof-Labs/collaboration-guidelines/"
        f"{shared_commit}/{relative}"
    )
    with urlopen(url, timeout=20) as source:
        (tmp_path / "publish.mjs").write_bytes(source.read())
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in (WHEEL, SOURCE):
        (dist / name).write_text(name)
    write_manifest(dist, (WHEEL, SOURCE))
    script = tmp_path / "strict-check.mjs"
    script.write_text("""
import assert from "node:assert/strict";
import { publishDraftRelease } from "./publish.mjs";

const repository = "Living-Proof-Labs/livingproof-common";
const tag = process.argv[2];
const calls = [];
const gh = (args) => {
  calls.push(args);
  if (args[0] === "release" && args[1] === "view") {
    return JSON.stringify({
      apiUrl: `https://api.github.com/repos/${repository}/releases/23`,
      isDraft: true,
      url: `https://github.com/${repository}/releases/tag/${tag}`,
      tagName: tag,
    });
  }
  if (args[0] === "api" && args[1] === `repos/${repository}/releases/23/assets`) {
    return JSON.stringify([[{ name: process.argv[3], id: 33, state: "uploaded" }]]);
  }
  assert.fail(`Unexpected mutation or read: ${args.join(" ")}`);
};
await assert.rejects(
  publishDraftRelease({
    assetPolicy: "strict", assetsInput: process.argv.slice(4).join("\\n"),
    repository, tag, token: "offline-test-token", gh,
  }),
  /Unexpected or duplicate release asset/,
);
assert.equal(calls.length, 2);
""")
    subprocess.run(
        ["node", str(script), f"v{VERSION}", DEBIAN, "dist/*.whl", "dist/*.tar.gz", "dist/SHA256SUMS"],
        cwd=tmp_path,
        check=True,
    )

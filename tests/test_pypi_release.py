# SPDX-License-Identifier: Apache-2.0
import hashlib
import io
import json
from pathlib import Path
import sys
import tarfile
import zipfile

import pytest
import yaml

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

import check_pypi_release as release_check
from pypi_handoff import PUBLIC_ASSETS, REPO

ROOT = Path(__file__).parents[1]
TAG = "v1.0.54"
VERSION = TAG[1:]
COMMIT = "c" * 40
WHEEL = f"livingproof_common-{VERSION}-py3-none-any.whl"
SOURCE = f"livingproof_common-{VERSION}.tar.gz"
DEB = f"python3-livingproof-common_{VERSION}_all.deb"
PROVENANCE = "livingproof_common/_build_provenance.json"


@pytest.fixture
def incoming(tmp_path):
    directory = tmp_path / "download"
    directory.mkdir()
    wheel = directory / WHEEL
    source = directory / SOURCE
    provenance = {"distribution": "livingproof-common", "package_version": VERSION,
                  "identity": {"commit": COMMIT, "state": "clean", "base_version": VERSION,
                               "distance": 0, "history": "tagged"}}

    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(PROVENANCE, json.dumps(provenance))

    def write_source(record):
        with tarfile.open(source, "w:gz") as archive:
            blob = json.dumps(record).encode()
            member = tarfile.TarInfo(f"livingproof_common-{VERSION}/src/{PROVENANCE}")
            member.size = len(blob)
            archive.addfile(member, io.BytesIO(blob))

    write_source(provenance)
    manifest = directory / "SHA256SUMS"
    release = {"tag_name": TAG, "immutable": True, "draft": False,
               "prerelease": False, "published_at": "2026-12-02T10:00:00Z",
               "html_url": f"https://github.com/{REPO}/releases/tag/{TAG}"}

    def write_sums(include_debian=True):
        hashes = [(p.name, release_check.digest(p)) for p in (wheel, source)]
        if include_debian:
            hashes.append((DEB, hashlib.sha256(b"Debian bytes not downloaded").hexdigest()))
        manifest.write_text("".join(f"{h}  {n}\n" for n, h in hashes))
        hashes.append((manifest.name, release_check.digest(manifest)))
        release["assets"] = [
            {"name": n, "digest": "sha256:" + h, "state": "uploaded"} for n, h in hashes
        ]
        (directory / "release.json").write_text(json.dumps(release))

    write_sums()
    return directory, release, write_sums, write_source


@pytest.mark.parametrize("has_debian", [True, False])
def test_only_exact_original_python_distributions_staged(incoming, tmp_path, has_debian):
    directory, release, write_sums, _ = incoming
    write_sums(include_debian=has_debian)
    assert (DEB in {asset["name"] for asset in release["assets"]}) is has_debian
    out = tmp_path / "pypi-dist"
    checksums = release_check.stage(directory, out, TAG, COMMIT)
    assert {p.name for p in out.iterdir()} == {WHEEL, SOURCE}
    for name in (WHEEL, SOURCE):
        assert (out / name).read_bytes() == (directory / name).read_bytes()
        assert f"{release_check.digest(out / name)}  {name}" in checksums.splitlines()


@pytest.mark.parametrize("tag", ["v1.0.51", "v1.0.52", "v1.0.53", "v1.0.54-rc.1", "v01.0.54"])
def test_historical_or_unstable_version_refused_before_staging(tmp_path, tag):
    with pytest.raises(ValueError, match="Only new stable Common"):
        release_check.stage(tmp_path / "does-not-exist", tmp_path / "out", tag, COMMIT)


@pytest.mark.parametrize("case", [
    "mutable", "draft", "prerelease", "tag", "wrong-repository", "commit", "tamper",
    "extra", "digest", "manifest", "missing", "symlink", "source-provenance", "ambiguous",
])
def test_refuses_invalid_release_before_creating_artifact(incoming, tmp_path, case):
    directory, release, write_sums, write_source = incoming
    source = directory / SOURCE
    commit = COMMIT
    if case == "mutable":
        release["immutable"] = False
    elif case == "draft":
        release["draft"] = True
    elif case == "prerelease":
        release["prerelease"] = True
    elif case == "tag":
        release["tag_name"] = "v1.0.55"
    elif case == "wrong-repository":
        release["html_url"] = release["html_url"].replace(REPO, "Fork/common")
    elif case == "commit":
        commit = "d" * 40
    elif case == "tamper":
        source.write_bytes(b"changed")
    elif case == "extra":
        (directory / "extra.whl").touch()
    elif case == "manifest":
        (directory / "SHA256SUMS").write_text("wrong")
    elif case == "missing":
        source.unlink()
    elif case == "ambiguous":
        release["assets"].append(release["assets"][1])
    elif case == "symlink":
        source.unlink()
        source.symlink_to("SHA256SUMS")
    elif case == "source-provenance":
        write_source({"identity": {"commit": "other-source"}})
        write_sums()
    else:
        release["assets"][1]["digest"] = "sha256:" + "0" * 64
    (directory / "release.json").write_text(json.dumps(release))
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        release_check.stage(directory, out, TAG, commit)
    assert not out.exists()


def workflow(name):
    # BaseLoader leaves the YAML-1.2 'on' key and expression values as strings.
    return yaml.load((ROOT / ".github/workflows" / name).read_text(), Loader=yaml.BaseLoader)


def test_automatic_release_handoff_and_job_permissions():
    upstream = workflow("verify.yml")
    relay = workflow("dispatch-pypi.yml")
    receiver = workflow("publish-pypi.yml")
    assert relay["on"] == {
        "workflow_run": {"workflows": [upstream["name"]], "types": ["completed"],
                         "branches": ["main"]},
    }
    assert any(step.get("name") == PUBLIC_ASSETS
               for step in upstream["jobs"]["publish"]["steps"])
    identify, dispatch = (relay["jobs"][name] for name in ("identify", "dispatch"))
    assert "github.ref_protected" in identify["if"]
    assert "workflow_run.event == 'push'" in identify["if"]
    assert "workflow_run.conclusion == 'success'" in identify["if"]
    assert "workflow_run.head_repository.id == github.event.repository.id" in identify["if"]
    assert identify["permissions"] == {"actions": "read", "contents": "read"}
    assert dispatch["permissions"] == {"actions": "write", "contents": "read"}
    assert dispatch["needs"] == "identify"
    assert "needs.identify.outputs.tag != ''" in dispatch["if"]
    assert len(dispatch["steps"]) == 1
    assert "/dispatch-pypi@03e25e8967c9c9ba482cc2742040348988081bca" in dispatch["steps"][0]["uses"]
    assert set(receiver["on"]) == {"workflow_dispatch"}
    prepare, publish = (receiver["jobs"][name] for name in ("prepare", "publish"))
    assert receiver["permissions"] == {}
    for job in (prepare, publish):
        assert "github.ref == 'refs/heads/main' && github.ref_protected" in job["if"]
        assert "github.actor == 'github-actions[bot]'" in job["if"]
    assert prepare["permissions"] == {"actions": "read", "contents": "read"}
    assert publish["needs"] == "prepare"
    assert publish["permissions"] == {"id-token": "write"}
    assert publish["environment"]["name"] == "pypi"
    download, guard, upload = publish["steps"]
    assert download["uses"].startswith("actions/download-artifact@")
    assert download["with"]["artifact-ids"] == "${{ needs.prepare.outputs.artifact-id }}"
    assert guard["uses"].endswith("/verify-pypi@03e25e8967c9c9ba482cc2742040348988081bca")
    assert guard["with"]["checksums"] == "${{ needs.prepare.outputs.checksums }}"
    assert upload["uses"] == "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
    assert upload["with"] == {"packages-dir": "pypi-dist/"}
    assert not any({"continue-on-error", "if", "run"} & step.keys()
                   for step in publish["steps"])



def test_uploader_metadata_check_runs_only_after_exact_staging_and_before_install_checks():
    receiver = workflow("publish-pypi.yml")
    prepare = receiver["jobs"]["prepare"]
    action = (
        "Living-Proof-Labs/collaboration-guidelines/.github/actions/"
        "check-pypi-metadata@75fd9fa12193002657426e4dcd61611e1efa41f5"
    )
    steps = prepare["steps"]
    (check,) = [i for i, step in enumerate(steps) if step.get("uses") == action]
    (stage,) = [i for i, step in enumerate(steps) if step.get("id") == "stage"]
    (install,) = [i for i, step in enumerate(steps) if "uv --no-config pip check" in step.get("run", "")]
    (retain,) = [i for i, step in enumerate(steps) if step.get("id") == "retain"]
    assert stage < check < install < retain
    assert steps[check]["with"] == {"packages-dir": "pypi-dist/"}
    assert prepare["permissions"] == {"actions": "read", "contents": "read"}
    assert "environment" not in prepare
    assert not any("twine" in step.get("run", "") for step in steps)
    assert not any(
        "check-pypi-metadata@" in step.get("uses", "")
        for step in receiver["jobs"]["publish"]["steps"]
    )

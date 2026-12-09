# SPDX-License-Identifier: Apache-2.0
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import zipfile

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

import check_pypi_release as release_check
from pypi_handoff import REPO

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



@pytest.mark.parametrize("damage", [None, "unavailable", "dirty", "wrong-commit", "sdist-only"])
def test_producer_rejects_unpublishable_provenance_before_release(incoming, damage):
    directory, _, _, write_source = incoming
    wheel = directory / WHEEL
    record = release_check.wheel_provenance(wheel)
    if damage == "sdist-only":
        write_source({"identity": {}})
    elif damage:
        mutations = {
            "unavailable": {"history": "unavailable", "state": "unknown", "commit": None,
                            "distance": None, "base_version": None},
            "dirty": {"state": "dirty"},
            "wrong-commit": {"commit": "d" * 40},
        }
        record["identity"].update(mutations[damage])
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr(PROVENANCE, json.dumps(record))
        write_source(record)

    # Run the exact pre-upload entry point, independently of receiver metadata.
    (directory / "release.json").unlink()
    result = subprocess.run([sys.executable, str(ROOT / "tools/check_pypi_release.py"),
                             "--verify-build", str(directory), TAG, COMMIT],
                            capture_output=True, text=True)
    if damage:
        assert result.returncode != 0
        error = ("Source provenance does not match" if damage == "sdist-only"
                 else "Released wheel was not built from the exact clean stable tag")
        assert error in result.stderr
    else:
        assert result.returncode == 0, result.stderr

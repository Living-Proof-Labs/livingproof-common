# SPDX-License-Identifier: Apache-2.0
import hashlib
import importlib.util
import json
from pathlib import Path
import zipfile
import sys

sys.path.insert(0, str(Path(__file__).parents[1] / "tools"))

import pytest

spec = importlib.util.spec_from_file_location(
    "pypi_release", Path(__file__).parents[1] / "tools/check_pypi_release.py")
release_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_check)


@pytest.fixture
def prepared(tmp_path, monkeypatch):
    wheel = tmp_path / "livingproof_common-1.0.51-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("livingproof_common/_build_provenance.json", json.dumps({
            "distribution": "livingproof-common", "package_version": "1.0.51",
            "identity": {"commit": release_check.COMMIT, "state": "clean", "base_version": "1.0.51",
                         "distance": 0, "history": "tagged"}}))
    source = tmp_path / "livingproof_common-1.0.51.tar.gz"
    source.write_bytes(b"fixture source bytes")
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in [wheel, source]}
    monkeypatch.setattr(release_check, "FILES", hashes)
    release = {"tag_name": "v1.0.51", "immutable": True, "draft": False,
               "prerelease": False, "published_at": "2026-12-01",
               "html_url": "https://github.com/Living-Proof-Labs/livingproof-common/releases/tag/v1.0.51",
               "assets": [{"name": n, "digest": "sha256:" + h, "state": "uploaded"} for n, h in hashes.items()]}
    ref = {"object": {"type": "commit", "sha": release_check.COMMIT,
                      "url": "https://api.github.com/repos/Living-Proof-Labs/"
                             f"livingproof-common/git/commits/{release_check.COMMIT}"}}
    sums = tmp_path / "SHA256SUMS"
    sums.write_text("".join(f"{h}  {n}\n" for n, h in hashes.items()))
    release["assets"] += [
        {"name": "SHA256SUMS", "state": "uploaded",
         "digest": "sha256:" + hashlib.sha256(sums.read_bytes()).hexdigest()},
        {"name": "python3-livingproof-common_1.0.51_all.deb", "state": "uploaded"}]
    (tmp_path / "release.json").write_text(json.dumps(release))
    return tmp_path, release, ref


def test_exact_release(prepared):
    release_check.check(*prepared)


@pytest.mark.parametrize("case", ["mutable", "draft", "tag", "commit", "tamper", "extra", "digest", "manifest", "missing", "symlink"])
def test_refuses_before_publication(prepared, case):
    directory, release, ref = prepared
    if case == "mutable":
        release["immutable"] = False
    elif case == "draft":
        release["draft"] = True
    elif case == "tag":
        release["tag_name"] = "v1.0.52"
    elif case == "commit":
        ref["object"]["sha"] = "0" * 40
    elif case == "tamper":
        (directory / "livingproof_common-1.0.51.tar.gz").write_bytes(b"changed")
    elif case == "extra":
        (directory / "extra.whl").write_bytes(b"extra")
    elif case == "manifest":
        (directory / "SHA256SUMS").write_text("wrong")
    elif case == "missing":
        (directory / "livingproof_common-1.0.51.tar.gz").unlink()
    elif case == "symlink":
        source = directory / "livingproof_common-1.0.51.tar.gz"
        source.unlink()
        source.symlink_to("SHA256SUMS")
    else:
        release["assets"][0]["digest"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError):
        release_check.check(*prepared)


def test_publication_is_manual_main_only_and_separate():
    text = (Path(__file__).parents[1] / '.github/workflows/publish-pypi.yml').read_text()
    assert 'workflow_dispatch:' in text
    assert 'pull_request' not in text and 'push:' not in text
    prepare, publish = text.split('  publish:\n')
    assert 'id-token: write' not in prepare
    assert 'needs: prepare' in publish and "needs.prepare.result == 'success'" in publish
    assert "github.ref == 'refs/heads/main'" in prepare
    assert "github.ref == 'refs/heads/main'" in publish
    assert 'name: pypi' in publish
    assert 'skip-existing' not in text and 'password:' not in text
    for digest in release_check.FILES.values():
        assert digest in publish

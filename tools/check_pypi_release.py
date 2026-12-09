# SPDX-License-Identifier: Apache-2.0
"""Stage the exact immutable Common wheel and source archive; never rebuild or publish."""

import json
import os
import re
from pathlib import Path
import shutil
import sys
import tarfile

from manual_release import STABLE, digest, released_wheel, require_wheel_identity, wheel_provenance
from pypi_handoff import REPO, SHA, eligible, require


def check(directory, tag, commit):
    """Return the original Python distributions and their authenticated hashes."""
    version = tag.removeprefix("v")
    source_name = f"livingproof_common-{version}.tar.gz"
    wheel_name = f"livingproof_common-{version}-py3-none-any.whl"
    names = {wheel_name, source_name, "release.json", "SHA256SUMS"}
    require({path.name for path in directory.iterdir()} == names, "Unexpected release inputs")
    require(all(path.is_file() and not path.is_symlink() for path in directory.iterdir()),
            "Release inputs must all be regular files")
    release = json.loads((directory / "release.json").read_text())
    require(release.get("html_url") == f"https://github.com/{REPO}/releases/tag/{tag}",
            "Expected a release from this repository")
    wheel = released_wheel(directory, tag, version, commit)
    source = directory / source_name
    (asset,) = [item for item in release["assets"]
                if item["name"] == source_name and item["state"] == "uploaded"]
    source_hash = digest(source)
    manifest = (directory / "SHA256SUMS").read_text().splitlines()
    lines = [line for line in manifest if line.split()[-1:] == [source_name]]
    require(lines == [f"{source_hash}  {source_name}"]
            and asset["digest"] == f"sha256:{source_hash}",
            "Source archive digest does not match the release and checksum manifest")

    require_source_provenance(source, version, wheel_provenance(wheel))
    return {wheel: digest(wheel), source: source_hash}


def require_source_provenance(source, version, wheel_record):
    """Require the original sdist to carry the authenticated wheel's source record."""
    provenance = "livingproof_common/_build_provenance.json"
    member_name = f"livingproof_common-{version}/src/{provenance}"
    with tarfile.open(source, "r:gz") as archive:
        (member,) = [item for item in archive.getmembers() if item.name == member_name]
        require(member.isfile() and member.size <= 65536, "Invalid source provenance member")
        with archive.extractfile(member) as stream:
            source_record = json.load(stream)
    require(source_record == wheel_record, "Source provenance does not match the released wheel")


def verify_build(directory, tag, commit):
    """Refuse unacceptable built archives before the immutable GitHub release."""
    require(re.fullmatch(rf"v{STABLE}", tag) and SHA.fullmatch(commit),
            "Expected an exact stable tag and source commit")
    version = tag[1:]
    wheel = directory / f"livingproof_common-{version}-py3-none-any.whl"
    source = directory / f"livingproof_common-{version}.tar.gz"
    require_source_provenance(source, version, require_wheel_identity(wheel, version, commit))


def stage(directory, output, tag, commit):
    require(eligible(tag) and SHA.fullmatch(commit), "Only new stable Common releases are eligible")
    files = check(directory, tag, commit)
    output.mkdir()
    for path in files:
        shutil.copyfile(path, output / path.name)
    return "".join(f"{sha}  {path.name}\n" for path, sha in files.items())


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--verify-build":
        verify_build(Path(sys.argv[2]), sys.argv[3], sys.argv[4])
        sys.exit(0)
    checksums = stage(Path(sys.argv[1]), Path(sys.argv[2]), os.environ["TAG"],
                      os.environ["SOURCE_SHA"])
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"checksums<<COMMON_PYPI_SUMS\n{checksums}COMMON_PYPI_SUMS\n")

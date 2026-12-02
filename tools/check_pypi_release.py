# SPDX-License-Identifier: Apache-2.0
"""Validate the exact first PyPI release; never build or upload distributions."""
import hashlib
import json
from pathlib import Path
import sys

from manual_release import released_wheel

TAG = "v1.0.51"
COMMIT = "296612f5249fbe6688a3ec1eaecef6738d77cdbd"
FILES = {
    "livingproof_common-1.0.51-py3-none-any.whl":
        "7730a8993eaef465c3c301e2f32411e9ebadfc2c31d9f74cec03d9722b51aed1",
    "livingproof_common-1.0.51.tar.gz":
        "365664906f1503e0a9504a2a394d9350b00c7ab64406c518efe0437a0193c6e2",
}


def check(directory, release, ref):
    if (release.get("tag_name") != TAG or release.get("immutable") is not True
            or release.get("draft") is not False or release.get("prerelease") is not False
            or not release.get("published_at")
            or release.get("html_url") !=
            f"https://github.com/Living-Proof-Labs/livingproof-common/releases/tag/{TAG}"):
        raise ValueError("Expected the reviewed immutable stable Common release")
    if ref.get("object") != {"type": "commit", "sha": COMMIT,
                            "url": f"https://api.github.com/repos/Living-Proof-Labs/"
                                   f"livingproof-common/git/commits/{COMMIT}"}:
        raise ValueError("Release tag does not identify the reviewed commit")
    directory = Path(directory)
    if {p.name for p in directory.iterdir()} != set(FILES) | {"release.json", "SHA256SUMS"}:
        raise ValueError("Release inputs must contain only the reviewed distributions and verification metadata")
    assets = {a["name"]: a for a in release["assets"]}
    for name, digest in FILES.items():
        path = directory / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Distribution must be a regular file")
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Distribution checksum mismatch")
        if assets.get(name, {}).get("digest") != f"sha256:{digest}":
            raise ValueError("Release asset digest mismatch")
    released_wheel(directory, TAG, TAG[1:], COMMIT)


if __name__ == "__main__":
    check(sys.argv[1], json.loads(Path(sys.argv[2]).read_text()),
          json.loads(Path(sys.argv[3]).read_text()))

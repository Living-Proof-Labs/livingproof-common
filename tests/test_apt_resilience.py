# SPDX-License-Identifier: Apache-2.0
"""tools/apt-install.sh, copied from livingproof-capability-report (its issue #187), must
survive an archive.ubuntu.com outage. Part of #60: PR 63's amd64 smoke failed three times on it
(runs 46421439844, 46422708666 and 46426022778).

Original livingproof-capability-report #187 notes:

Since about 18:30 AEDT on 29 November 2026, archive.ubuntu.com and
security.ubuntu.com refused or timed out from amd64 runners. ``apt-get update``
only warned, so ``apt-get install`` then failed with "Unable to locate package
python3" in ``tools/Dockerfile.packages`` (runs 46242994315 and 46243375499).
arm64 images use ports.ubuntu.com and stayed green.

These tests run ``tools/apt-install.sh`` against a stub ``apt-get`` that fails
``update`` whenever a configured source names a host that is down.
"""

import os
import re
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/apt-install.sh"

UBUNTU_AMD64_SOURCES = """Types: deb
URIs: http://archive.ubuntu.com/ubuntu/
Suites: noble noble-updates noble-backports
Components: main universe restricted multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg

Types: deb
URIs: http://security.ubuntu.com/ubuntu/
Suites: noble-security
Components: main universe restricted multiverse
Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg
"""
UBUNTU_ARM64_SOURCES = UBUNTU_AMD64_SOURCES.replace(
    "http://archive.ubuntu.com/ubuntu/", "http://ports.ubuntu.com/ubuntu-ports/"
).replace("http://security.ubuntu.com/ubuntu/", "http://ports.ubuntu.com/ubuntu-ports/")
DEBIAN_SOURCES = """Types: deb
URIs: http://deb.debian.org/debian
Suites: bookworm bookworm-updates
Components: main
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
"""
UBUNTU_RELEASE = 'PRETTY_NAME="Ubuntu 24.04.3 LTS"\nID=ubuntu\nVERSION_CODENAME=noble\n'
DEBIAN_RELEASE = (
    'PRETTY_NAME="Debian GNU/Linux 12 (bookworm)"\nID=debian\nVERSION_CODENAME=bookworm\n'
)

STUB = """#!/bin/sh
# Stub apt-get: log the call and the URIs it would use; fail update on a down host.
uris=$(grep -h '^URIs:' "$LPL_APT_SOURCES_DIR"/* | tr '\\n' ' ')
printf '%s | %s\\n' "$*" "$uris" >> "$STUB_LOG"
case " $* " in
  *" update "*)
    for host in $STUB_DOWN; do
      case "$uris" in *"$host"*) echo "E: Failed to fetch from $host" >&2; exit 100;; esac
    done;;
esac
exit 0
"""


def run(
    tmp_path, *, os_release, sources, arch, down, args=("python3",), stub_text=STUB, extra=None
):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "apt-get"
    stub.write_text(stub_text)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    sources_dir = tmp_path / "sources.list.d"
    sources_dir.mkdir()
    name = "ubuntu.sources" if "ubuntu" in os_release else "debian.sources"
    (sources_dir / name).write_text(sources)
    release = tmp_path / "os-release"
    release.write_text(os_release)
    log = tmp_path / "apt.log"
    log.touch()
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "LPL_APT_SOURCES_DIR": str(sources_dir),
        "LPL_OS_RELEASE": str(release),
        "LPL_APT_ARCH": arch,
        "STUB_LOG": str(log),
        "STUB_DOWN": " ".join(down),
        **(extra or {}),
    }
    result = subprocess.run(
        ["sh", str(SCRIPT), *args],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        # A hung apt attempt must fail the test, not hang it.
        timeout=60,
        start_new_session=True,
    )
    calls = [line.split(" | ") for line in log.read_text().splitlines()]
    after = (sources_dir / name).read_text()
    return result, calls, after, sorted(p.name for p in sources_dir.iterdir())


def updates(calls):
    return [uris for call, uris in calls if " update" in f" {call}"]


def installs(calls):
    return [(call, uris) for call, uris in calls if " install " in f" {call} "]


def test_amd64_falls_back_to_another_mirror_when_archive_is_down(tmp_path):
    result, calls, after, names = run(
        tmp_path,
        os_release=UBUNTU_RELEASE,
        sources=UBUNTU_AMD64_SOURCES,
        arch="amd64",
        down=["archive.ubuntu.com", "security.ubuntu.com"],
        args=("--no-install-recommends", "python3", "dpkg-dev"),
    )
    assert result.returncode == 0, result.stderr
    tried = updates(calls)
    assert "archive.ubuntu.com" in tried[0]
    assert len(tried) >= 2
    fallback = tried[-1]
    assert "archive.ubuntu.com" not in fallback.replace("azure.archive.ubuntu.com", "")
    assert "security.ubuntu.com" not in fallback
    assert "ports.ubuntu.com" not in fallback
    [(install, uris)] = installs(calls)
    assert uris == fallback
    assert install.endswith("install -y --no-install-recommends python3 dpkg-dev")
    # The image keeps its own sources; only the build used the fallback.
    assert after == UBUNTU_AMD64_SOURCES
    assert names == ["ubuntu.sources"]
    assert re.search(r"using .*(azure|mirror)", result.stderr), result.stderr


def test_amd64_fallback_serves_every_pocket_with_the_archive_keyring(tmp_path):
    seen = tmp_path / "seen"
    seen.mkdir()
    (tmp_path / "case").mkdir()
    copying_stub = STUB.replace(
        'case " $* " in',
        'cat "$LPL_APT_SOURCES_DIR"/* > "$SEEN/$(wc -l < "$STUB_LOG")"\ncase " $* " in',
    )
    assert copying_stub != STUB
    result, _, _, _ = run(
        tmp_path / "case",
        os_release=UBUNTU_RELEASE,
        sources=UBUNTU_AMD64_SOURCES,
        arch="amd64",
        down=["archive.ubuntu.com", "security.ubuntu.com"],
        stub_text=copying_stub,
        extra={"SEEN": str(seen)},
    )
    assert result.returncode == 0, result.stderr
    final = max(seen.iterdir(), key=lambda p: int(p.name)).read_text()
    assert re.search(r"^Suites: noble noble-updates noble-backports noble-security$", final, re.M)
    assert "Signed-By: /usr/share/keyrings/ubuntu-archive-keyring.gpg" in final
    assert "Trusted" not in final and "allow-insecure" not in final.lower()


def test_every_update_retries_times_out_and_fails_on_any_index_error(tmp_path):
    result, calls, _, _ = run(
        tmp_path,
        os_release=UBUNTU_RELEASE,
        sources=UBUNTU_AMD64_SOURCES,
        arch="amd64",
        down=["archive.ubuntu.com"],
    )
    assert result.returncode == 0, result.stderr
    for call, _ in calls:
        assert re.search(r"-o Acquire::Retries=[1-9]", call), call
        assert re.search(r"-o Acquire::http::Timeout=[1-9][0-9]*", call), call
    for call, _ in calls:
        if " update" in f" {call}":
            # Without this apt-get update only warns, and install fails later with
            # "Unable to locate package"; the mirror loop would never move on.
            assert "--error-on=any" in call, call


def test_amd64_uses_the_image_sources_when_archive_is_up(tmp_path):
    result, calls, after, _ = run(
        tmp_path,
        os_release=UBUNTU_RELEASE,
        sources=UBUNTU_AMD64_SOURCES,
        arch="amd64",
        down=[],
    )
    assert result.returncode == 0, result.stderr
    assert len(updates(calls)) == 1
    assert "archive.ubuntu.com" in updates(calls)[0]
    assert after == UBUNTU_AMD64_SOURCES


def test_amd64_fails_with_a_clear_message_when_every_mirror_is_down(tmp_path):
    result, calls, after, names = run(
        tmp_path,
        os_release=UBUNTU_RELEASE,
        sources=UBUNTU_AMD64_SOURCES,
        arch="amd64",
        down=["ubuntu.com", "kernel.org", "http"],
    )
    assert result.returncode != 0
    assert len(updates(calls)) >= 3
    assert not installs(calls)
    assert "every apt source failed" in result.stderr
    assert after == UBUNTU_AMD64_SOURCES
    assert names == ["ubuntu.sources"]


@pytest.mark.parametrize(
    ("os_release", "sources", "arch", "host"),
    [
        (UBUNTU_RELEASE, UBUNTU_ARM64_SOURCES, "arm64", "ports.ubuntu.com"),
        (DEBIAN_RELEASE, DEBIAN_SOURCES, "amd64", "deb.debian.org"),
    ],
    ids=["ubuntu-arm64-ports", "debian"],
)
def test_other_systems_keep_their_own_sources(tmp_path, os_release, sources, arch, host):
    ok, calls, after, _ = run(tmp_path, os_release=os_release, sources=sources, arch=arch, down=[])
    assert ok.returncode == 0, ok.stderr
    assert [host in uris for uris in updates(calls)] == [True]
    assert after == sources
    (tmp_path / "down").mkdir()
    down, calls, after, _ = run(
        tmp_path / "down", os_release=os_release, sources=sources, arch=arch, down=[host]
    )
    assert down.returncode != 0
    assert len(updates(calls)) == 1
    assert after == sources


def test_clean_install_smoke_installs_through_the_resilient_script():
    smoke = (ROOT / "tools/smoke.sh").read_text()
    assert '"$PWD/tools/apt-install.sh:/apt-install.sh:ro"' in smoke
    assert 'sh /apt-install.sh "$2"' in smoke
    assert '/packages/python3-livingproof-common_${version}_all.deb' in smoke
    assert not re.search(r"apt-get\s+(-\S+\s+)*(update|install)", smoke), smoke
    # Both distributions are still installed from the built packages using pinned digests.
    assert re.search(r"debian:12-slim@sha256:[0-9a-f]{64}", smoke)
    assert re.search(r"ubuntu:24\.04@sha256:[0-9a-f]{64}", smoke)


def test_the_copied_script_matches_its_capability_report_source_header():
    text = SCRIPT.read_text()
    assert text.startswith(
        "#!/bin/sh\n# Install apt packages without depending on one Ubuntu mirror"
    )
    assert "set -eu" in text


HANGING_STUB = STUB.replace(
    'case "$uris" in *"$host"*) echo "E: Failed to fetch from $host" >&2; exit 100;; esac',
    'case "$uris" in *"$host"*) exec sleep 600;; esac',
)


def test_a_silently_dropped_archive_cannot_stall_the_fallback(tmp_path):
    """PR 63 run 46431292274: in ubuntu:24.04, `apt-get update` against an archive whose
    connections were silently dropped printed `Ign:6 ... noble InRelease` at 13:45:39Z and
    never returned (cancelled at 15:02:39Z). Each update attempt must be time-bounded so
    the script moves on to the next mirror."""
    import time

    assert HANGING_STUB != STUB
    started = time.monotonic()
    result, calls, after, _ = run(
        tmp_path,
        os_release=UBUNTU_RELEASE,
        sources=UBUNTU_AMD64_SOURCES,
        arch="amd64",
        down=["archive.ubuntu.com", "security.ubuntu.com"],
        stub_text=HANGING_STUB,
        extra={"LPL_APT_UPDATE_TIMEOUT": "2"},
    )
    elapsed = time.monotonic() - started
    assert result.returncode == 0, result.stderr
    assert elapsed < 30, elapsed
    # The stub's "archive.ubuntu.com" also matches azure.archive.ubuntu.com, so both the
    # image's sources and the first fallback hang; the script must reach the next mirror.
    assert len(updates(calls)) == 3
    assert "mirrors.edge.kernel.org" in updates(calls)[-1]
    assert after == UBUNTU_AMD64_SOURCES


def test_every_update_attempt_has_a_default_time_bound():
    """Vera's review of PR 63: `timeout` without `-k` only sends SIGTERM, so an
    apt-get that ignores it would still hang (issue #55; capability-report PR 270).
    Each update attempt sends SIGKILL 10 seconds after the SIGTERM. Install stays
    unbounded; the job's timeout-minutes covers it."""
    text = SCRIPT.read_text()
    assert 'timeout -k 10 "${LPL_APT_UPDATE_TIMEOUT:-120}" apt-get' in text
    assert not re.search(r"timeout[^\n]*apt-get \$apt_options install", text)

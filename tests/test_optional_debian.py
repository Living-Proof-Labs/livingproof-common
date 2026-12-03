"""Exercise the actual hosted Debian shell block against bounded fixtures."""

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/verify.yml"
VERSION = "1.0.56"
WHEEL = f"livingproof_common-{VERSION}-py3-none-any.whl"
SOURCE = f"livingproof_common-{VERSION}.tar.gz"
DEBIAN = f"python3-livingproof-common_{VERSION}_all.deb"


@pytest.mark.parametrize("job", ["verify", "publish"])
@pytest.mark.parametrize("fail_at", ["build", "smoke", None])
def test_optional_debian_preserves_a_verified_python_candidate(tmp_path, job, fail_at):
    steps = yaml.safe_load(WORKFLOW.read_text())["jobs"][job]["steps"]
    optional = next(step for step in steps if step.get("id") == "debian")
    assert optional["continue-on-error"] is True
    assert "timeout --kill-after=10s 8m" in optional["run"]
    assert [s["run"] for s in steps if s.get("run") in (
        "task package:python", "task smoke:python"
    )] == ["task package:python", "task smoke:python"]
    assert all(
        not s.get("continue-on-error", False) for s in steps
        if s.get("run") in ("task package:python", "task smoke:python")
    )
    warning = next(step for step in steps if step.get("name") == "Report skipped Debian publication")
    assert "steps.debian.outcome == 'failure'" in warning["if"]
    assert "::warning::" in warning["run"]

    dist = tmp_path / "dist"
    dist.mkdir()
    for name in (WHEEL, SOURCE):
        (dist / name).write_text(name)
    env = {
        **os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
        "PYTHON": os.sys.executable, "PACKAGE": str(ROOT / "tools/package.py"),
        "VERSION": VERSION, "DEBIAN": DEBIAN, "FAIL_AT": fail_at or "",
    }
    task = tmp_path / "task"
    task.write_text("""#!/bin/sh
set -eu
echo "$1" >> calls
case "$1" in
  package:debian)
    printf '%s\n' "candidate bytes" > "dist/$DEBIAN"
    test "$FAIL_AT" != build
    ;;
  smoke:debian)
    test "$FAIL_AT" != smoke
    "$PYTHON" "$PACKAGE" include-debian
    ;;
  *) exit 2 ;;
esac
""")
    task.chmod(0o755)
    manifest = dist / "SHA256SUMS"
    python_manifest = "wheel evidence\nsource evidence\n"
    manifest.write_text(python_manifest)
    result = subprocess.run(["bash", "-c", optional["run"]], cwd=tmp_path, env=env)
    calls = (tmp_path / "calls").read_text().splitlines()
    assert calls == ["package:debian"] + ([] if fail_at == "build" else ["smoke:debian"])

    # The corresponding publication selector checks the actual outcome, not the
    # continue-on-error conclusion (which is success even when the step failed).
    asset_step = (
        next(s for s in steps if "publish-draft-release@" in s.get("uses", ""))
        if job == "publish"
        else next(s for s in steps if s.get("with", {}).get("name", "").startswith("library-packages"))
    )
    paths = asset_step["with"]["assets" if job == "publish" else "path"]
    assert "steps.debian.outcome == 'success'" in paths
    assert "dist/*.deb" not in paths
    assert "dist/*.whl" in paths and "dist/*.tar.gz" in paths and "dist/SHA256SUMS" in paths
    if fail_at:
        assert result.returncode != 0
        assert manifest.read_text() == python_manifest
    else:
        assert result.returncode == 0
        assert {line.split("  ", 1)[1] for line in manifest.read_text().splitlines()} == {
            WHEEL, SOURCE, DEBIAN,
        }


def test_debian_smoke_uses_exact_candidate_version(tmp_path):
    docker = tmp_path / "docker"
    docker.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" >> calls\n")
    docker.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "VERSION": VERSION}
    subprocess.run(["sh", str(ROOT / "tools/smoke.sh"), "debian"], cwd=tmp_path, env=env, check=True)
    assert (tmp_path / "calls").read_text().splitlines().count(f"/packages/{DEBIAN}") == 2

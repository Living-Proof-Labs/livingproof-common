"""The locked pypa/build dev tool builds the same wheel as uv build (Vera review of #15)."""

import importlib.metadata
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tomllib
import zipfile

import pytest
from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]


def build_floor_problems(dev: list[str], packages: list[dict]) -> list[str]:
    """Problems when the dev build floor and the locked build disagree.

    The floor is the true minimum, so the lock may hold any version at or above it.
    """
    floors = [Requirement(spec) for spec in dev if Requirement(spec).name == "build"]
    if len(floors) != 1:
        return [f"expected one build requirement in the dev group, found {len(floors)}"]
    locked = [package["version"] for package in packages if package.get("name") == "build"]
    if len(locked) != 1:
        return [f"expected one locked build, found {locked}"]
    if not floors[0].specifier.contains(locked[0], prereleases=True):
        return [f"locked build {locked[0]} does not satisfy {floors[0]}"]
    return []


def test_build_floor_lock_and_installed_version_agree():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())
    packages = tomllib.loads((ROOT / "uv.lock").read_text())["package"]
    dev = project["dependency-groups"]["dev"]
    assert build_floor_problems(dev, packages) == []
    [locked] = [package["version"] for package in packages if package["name"] == "build"]
    assert importlib.metadata.version("build") == locked


def test_a_lock_above_the_build_floor_passes_and_one_below_is_refused():
    dev = ["pytest>=8.4.2", "build>=1.6.1"]
    assert build_floor_problems(dev, [{"name": "build", "version": "1.6.1"}]) == []
    assert build_floor_problems(dev, [{"name": "build", "version": "1.7.0"}]) == []
    assert build_floor_problems(dev, [{"name": "build", "version": "1.6.0"}]) == [
        "locked build 1.6.0 does not satisfy build>=1.6.1"
    ]


@pytest.mark.skipif(
    not os.environ.get("LIVINGPROOF_NETWORK"),
    reason="set LIVINGPROOF_NETWORK=1 (isolated build fetches hatchling)",
)
def test_pypa_build_wheel_matches_uv_build(tmp_path):
    source = tmp_path / "project"
    shutil.copytree(
        ROOT,
        source,
        ignore=shutil.ignore_patterns(
            ".git", ".venv", "dist", "artifacts", "__pycache__", ".pytest_cache", ".ruff_cache"
        ),
    )
    env = {k: v for k, v in os.environ.items() if not k.startswith("SETUPTOOLS_SCM_")}
    env["SETUPTOOLS_SCM_PRETEND_VERSION"] = "1.2.3"
    subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(tmp_path / "uv")],
        cwd=source,
        env=env,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(tmp_path / "pypa")],
        cwd=source,
        env=env,
        check=True,
        capture_output=True,
    )
    uv_wheel = next((tmp_path / "uv").glob("*.whl"))
    pypa_wheel = next((tmp_path / "pypa").glob("*.whl"))
    assert uv_wheel.name == pypa_wheel.name
    with zipfile.ZipFile(uv_wheel) as left, zipfile.ZipFile(pypa_wheel) as right:
        assert sorted(left.namelist()) == sorted(right.namelist())
        for name in left.namelist():
            assert left.read(name) == right.read(name), name

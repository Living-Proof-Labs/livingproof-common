"""Keep Common on the shared GHCR development and browser images with no Dockerfile."""

import json
import re
import tomllib
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
DEVELOPMENT_IMAGE_RE = (
    r"^ghcr\.io/living-proof-labs/livingproof:\d+\.\d+\.\d+-development"
    r"@sha256:[0-9a-f]{64}$"
)
BROWSER_IMAGE_RE = (
    r"^ghcr\.io/living-proof-labs/browser-development:\d+\.\d+\.\d+"
    r"@sha256:[0-9a-f]{64}$"
)


def test_no_dockerfile_and_shared_pinned_compose_images():
    assert not (ROOT / "Dockerfile").exists()
    assert not (ROOT / ".dockerignore").exists()
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
    services = compose["services"]
    tooling = services["tooling"]
    documentation = services["documentation"]

    assert "build" not in tooling
    assert re.fullmatch(DEVELOPMENT_IMAGE_RE, tooling["image"])
    assert tooling["user"] == "${LOCAL_UID:-1000}:${LOCAL_GID:-1000}"
    assert tooling["working_dir"] == "/workspace/common"
    assert tooling["environment"]["UV_PROJECT_ENVIRONMENT"] == "/opt/livingproof-dev/common-venv"
    assert tooling["environment"]["UV_CACHE_DIR"] == "/opt/livingproof-dev/common-cache"
    assert tooling["environment"]["UV_PYTHON_DOWNLOADS"] == "never"
    assert "/opt/livingproof-dev/common-venv/bin:" in tooling["environment"]["PATH"]
    assert "/opt/livingproof-dev/venv" not in tooling["environment"]["PATH"]
    assert "common-dev:/opt/livingproof-dev" in tooling["volumes"]
    assert ".:/workspace/common" in tooling["volumes"]

    assert "build" not in documentation
    assert "extends" not in documentation
    assert re.fullmatch(BROWSER_IMAGE_RE, documentation["image"])
    assert documentation["user"] == "${LOCAL_UID:-1000}:${LOCAL_GID:-1000}"
    assert documentation["working_dir"] == "/workspace/common"
    assert documentation["environment"]["HOME"] == "/tmp"
    assert (
        documentation["environment"]["UV_PROJECT_ENVIRONMENT"]
        == "/workspace/common/artifacts/.docs-venv"
    )
    assert documentation["environment"]["UV_CACHE_DIR"] == "/tmp/common-docs-cache"
    assert documentation["environment"]["UV_PYTHON_DOWNLOADS"] == "never"
    assert "/workspace/common/artifacts/.docs-venv/bin:" in documentation["environment"]["PATH"]
    assert "PLAYWRIGHT_BROWSERS_PATH" not in documentation["environment"]
    assert ".:/workspace/common" in documentation["volumes"]


def test_devcontainer_taskfiles_and_lock_match_shared_images():
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())
    devcontainer = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())
    assert devcontainer["dockerComposeFile"] == "../compose.yaml"
    assert devcontainer["service"] == "tooling"
    assert (
        devcontainer["workspaceFolder"]
        == compose["services"]["tooling"]["working_dir"]
        == "/workspace/common"
    )
    assert devcontainer["remoteUser"] == "vscode"
    assert devcontainer["postCreateCommand"] == "task -t Taskfile.runtime.yml setup"

    host_tasks = (ROOT / "Taskfile.yml").read_text()
    runtime_tasks = (ROOT / "Taskfile.runtime.yml").read_text()
    archive_check = (ROOT / "tools/run_archive_check.sh").read_text()
    assert "--build" not in host_tasks
    assert "--build" not in archive_check
    assert "playwright install" not in runtime_tasks
    assert "uv sync --locked --no-install-project --group docs-test --no-python-downloads" in (
        runtime_tasks
    )

    lock = tomllib.loads((ROOT / "uv.lock").read_text())
    [playwright] = [pkg for pkg in lock["package"] if pkg["name"] == "playwright"]
    # Match the Python driver to the revision bundled in browser-development.
    assert playwright["version"] == "1.66.1"

    smoke = (ROOT / "tools/smoke.sh").read_text()
    assert re.search(r"python:3\.12-slim-bookworm@sha256:[0-9a-f]{64}", smoke)
    assert re.search(r"debian:12-slim@sha256:[0-9a-f]{64}", smoke)
    assert re.search(r"ubuntu:24\.04@sha256:[0-9a-f]{64}", smoke)


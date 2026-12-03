"""Keep Common's tooling stage on the shared image without sharing its venv."""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_tooling_uses_one_pinned_shared_development_stage():
    dockerfile = (ROOT / "Dockerfile").read_text()
    development, documentation = dockerfile.split("FROM development AS documentation-test")
    assert re.search(
        r"^FROM ghcr\.io/living-proof-labs/livingproof:\d+\.\d+\.\d+-development"
        r"@sha256:[0-9a-f]{64} AS development$",
        development,
        re.MULTILINE,
    )
    assert re.findall(r"^FROM ", development, re.MULTILINE) == ["FROM "]
    assert "apt-get" not in development
    assert "useradd" not in development
    assert re.findall(r"^USER (.+)$", development, re.MULTILINE) == ["root", "vscode"]
    assert "/opt/livingproof-dev" not in development
    assert "/opt/common-venv/bin:" in development
    assert "playwright install-deps chromium" in documentation
    assert documentation.rstrip().endswith("USER vscode")


def test_compose_and_devcontainer_keep_isolated_workspace_and_editable_environment():
    dockerfile = (ROOT / "Dockerfile").read_text()
    compose = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["tooling"]
    devcontainer = json.loads((ROOT / ".devcontainer/devcontainer.json").read_text())
    assert compose["build"]["target"] == "development"
    assert compose["user"] == "${LOCAL_UID:-1000}:${LOCAL_GID:-1000}"
    assert devcontainer["dockerComposeFile"] == "../compose.yaml"
    assert devcontainer["service"] == "tooling"
    assert devcontainer["workspaceFolder"] == compose["working_dir"] == "/workspace/common"
    assert devcontainer["remoteUser"] == "vscode"
    for name, path, volume in (
        ("UV_PROJECT_ENVIRONMENT", "/opt/common-venv", "common-venv"),
        ("UV_CACHE_DIR", "/opt/common-cache", "common-cache"),
    ):
        assert f"{name}={path}" in dockerfile
        assert f"{volume}:{path}" in compose["volumes"]
    assert "chmod 1777 /opt/common-venv /opt/common-cache" in dockerfile

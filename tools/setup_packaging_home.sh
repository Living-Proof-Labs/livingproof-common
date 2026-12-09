#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# The build provenance probe drops all GIT_* variables. Give it one protected
# safe.directory entry in a fresh job home rather than a Git environment override.
set -euo pipefail
umask 077
job_home="$(mktemp -d "${RUNNER_TEMP:?}/common-git.XXXXXX")"
git config --file "$job_home/.gitconfig" --add safe.directory "$(pwd -P)"
{
  printf 'HOME=%s\n' "$job_home"
  printf 'XDG_CONFIG_HOME=%s\n' "$job_home/.config"
} >> "${GITHUB_ENV:?}"

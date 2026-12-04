#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Usage: tools/run_archive_check.sh DISTRIBUTION_DIR VERSION
# Run the archive checks in the shared development image (compose service "tooling"), as the
# checkout owner. DISTRIBUTION_DIR must be inside the checkout, which the service mounts.
set -euo pipefail
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$root"
dist=$(realpath --relative-to="$root" "$1")
case "$dist" in ..*) echo "Distribution directory must be inside the checkout" >&2; exit 1;; esac
LOCAL_UID=$(id -u) LOCAL_GID=$(id -g) \
  docker compose run --build --rm tooling bash tools/check_pypi_archives.sh "$dist" "$2"

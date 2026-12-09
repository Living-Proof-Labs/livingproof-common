#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Install the wheel and the source archive separately, each in a fresh environment, and exercise
# them. Runs inside the shared development image through tools/run_archive_check.sh.
set -euo pipefail
dist=$(realpath "$1")
version=$2
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
cd "$scratch"
for archive in "livingproof_common-$version-py3-none-any.whl" "livingproof_common-$version.tar.gz"; do
  env_dir=$(mktemp -d -p "$scratch")
  if [[ "$version" == *.dev* ]]; then
    # Forecasts encode the source SHA as a decimal number too large for uv.
    python3.12 -m venv "$env_dir"
    "$env_dir/bin/python" -m pip install --index-url https://pypi.org/simple "$dist/$archive"
    "$env_dir/bin/python" -m pip check
  else
    uv --no-config venv --python 3.12 --no-python-downloads "$env_dir"
    uv --no-config --no-cache pip install --python "$env_dir/bin/python" \
      --index-url https://pypi.org/simple "$dist/$archive"
    uv --no-config pip check --python "$env_dir/bin/python"
  fi
  "$env_dir/bin/python" -I "$root/tools/installed_archive.py" check "$version"
done

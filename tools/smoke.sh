#!/bin/sh
# Linux host checks: Docker only, no host Python or nested Docker.
set -eu
probe='from importlib.metadata import distribution; from pathlib import Path; import livingproof_common; from livingproof_common.versioning import Consumer,current_version; d=distribution("livingproof-common"); assert not d.entry_points; v=current_version(Consumer("livingproof-common",Path(livingproof_common.__file__).parent)); assert v[2]=="recorded-build",v; print(v)'
version=${VERSION:-0.0.0}
case "${1:-}" in
  python)
    docker run --rm --network=none -v "$PWD/dist:/packages:ro" python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 sh -ec 'pip install --no-index "$2" && python -c "$1"' sh "$probe" "/packages/livingproof_common-${version}-py3-none-any.whl"
    ;;
  debian)
    # tools/apt-install.sh (from livingproof-capability-report #187) falls back to another
    # official Ubuntu mirror when archive.ubuntu.com is unreachable from amd64 runners.
    for image in \
      debian:12-slim@sha256:8fc23199a66929a35c183c2592c022cd5a99f07fd512fc0e1b9cee4b7329fe2c \
      ubuntu:24.04@sha256:168a88cc61bdd95c8f871e3903d4e0a525e340c2b28a70dadd6d1503ecc7c391; do
      docker run --rm -v "$PWD/dist:/packages:ro" -v "$PWD/tools/apt-install.sh:/apt-install.sh:ro" "$image" sh -ec 'sh /apt-install.sh "$2" && python3 -c "$1"' sh "$probe" "/packages/python3-livingproof-common_${version}_all.deb"
    done
    ;;
  *)
    echo "Usage: tools/smoke.sh {python|debian}" >&2
    exit 2
    ;;
esac

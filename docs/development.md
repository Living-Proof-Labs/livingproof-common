# Development

## Develop with the existing environment

The host needs Git, Docker Engine with Compose v2, and Task 3.54.0 on PATH.
It needs permission to use the existing Docker daemon and public network access
to GitHub, Docker Hub, ghcr.io, Debian package mirrors and Python package indexes.
Python, uv, Git test tooling and Debian packaging tools run inside the container.
No credentials, host Python installation or global settings changes are needed.

```sh
git clone https://github.com/Living-Proof-Labs/livingproof-common.git
cd livingproof-common
# For hosts whose checkout owner is not uid/gid 1000:
export LOCAL_UID=$(id -u) LOCAL_GID=$(id -g)
task setup
task verify
task package
task smoke
```

`task setup` pulls the pinned shared development image and synchronizes the committed
lock into the shared development volume. Other host tasks reuse that image and
volume. If Task is not on the saved environment PATH, that is a bootstrap gap, not a
requirement to install Python. Do not bypass TLS or modify firewall/credentials to
repair builds. Inside the development container, run `task -t Taskfile.runtime.yml verify`.
It runs inside the same shared development image and never requires nested Docker.

Serve `artifacts/docs/html/` over HTTP for generated API/Task reference and
`artifacts/coverage/index.html` for software coverage. Tests write
`artifacts/tests.xml`; CI publishes individual cases and retains reports 30 days.
Linux amd64 and arm64 are CI targets; macOS/Windows host behavior is unverified.

## Packages and release

`VERSION=1.0.0 task package` builds a wheel, source distribution, and optional
`python3-livingproof-common_1.0.0_all.deb` candidate. Run `VERSION=1.0.0 task smoke`
to check installed packages in clean upstream containers and include Debian in
`SHA256SUMS` only after both Debian install checks pass. `task package:python`
builds the required Python files, and `tools/run_archive_check.sh` installs and
checks each archive inside the shared development image. `task smoke:python` and
`task smoke:debian` run as optional clean-image checks outside the required
Repository verification gate; CI treats clean-image smoke failures as non-blocking
and releases the verified Python files even if the optional Debian package is
unavailable.
VERSION controls package metadata only; build identity still describes the
actual checkout. There is no
executable or runtime application container. See [PyPI publication](pypi-publication.md) for the
Python distribution workflow.
Install the release wheel with pip/uv; Debian consumers depend on
`python3-livingproof-common` and install its downloaded `.deb` alongside theirs
using apt. No apt repository is introduced.

Release automation uses [collaboration-guidelines v7.8.2](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v7.8.2/.github/workflows/semantic-release.yml), assembles a draft
release only after verified main, tests installed packages and attaches artifacts
before publication. Main is release-first: a push runs no version forecast;
tests and the browser-tested development manual gate `release`, and the Pages manual
is built and sealed afterwards from the release's version, tag and commit only. The engineering lead may merge once required checks pass on the exact head revision and verification evidence is recorded. Consumers update their pins through tested pull requests; plugin management
stays with the Living Proof command home.

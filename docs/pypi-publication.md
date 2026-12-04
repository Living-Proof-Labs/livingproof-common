# Common publication to PyPI

Common's ordinary protected-main release verifies both runner architectures,
builds and tests the release distributions, and publishes and verifies the
immutable GitHub release. The PyPI handoff does not need the whole verification
run to succeed. The run may conclude `success` or `failure`, never `cancelled`
or `skipped`, so an unrelated job such as the documentation deploy cannot
block PyPI. What it needs is that, in that exact run attempt, the `release / release`
and `publish` jobs each succeeded exactly once and the publish job verified
the public release assets. If the publish job was skipped there is no release
and nothing is queued. The sender passes those two job names to the shared
`dispatch-pypi` action as `required-jobs`. It queues the existing `publish-pypi.yml` workflow on protected `main` using
the repository's short-lived GitHub job token. No manual dispatch or PyPI
secret is required. Only stable releases after 1.0.53 are eligible; this does
not backfill prior GitHub releases or republish Common 1.0.51. A main release
already running when the relay is enabled is also ineligible if its tagged
source did not include the relay.

The receiver does not trust the sender's check. It reads the same original
run attempt and its complete job list from GitHub and applies the same rule:
the run concluded `success` or `failure`, and `release / release` and `publish`
each succeeded exactly once in that attempt for the release commit. A failed
required job is refused even if a later rerun of the workflow succeeded, and a
failed unrelated job is not. It also checks the tag's source commit. It stages the original wheel and source archive by checking
GitHub's reported asset digests, the checksummed manifest, and the embedded
source provenance. Twine checks the metadata, and each archive is installed
in a clean environment against public PyPI and checked with a Common import.
The upload job downloads just the tested distributions from the same run by
exact artifact ID, rechecks the hashes, and uploads through the pinned PyPA
publisher. It cannot build distributions or write to GitHub. The GitHub
release ships the Debian package only after its optional smoke checks pass.
A Debian failure warns without blocking the Python release or handoff. PyPI
never receives the Debian package. The publisher refuses a draft containing
unexpected files or bytes, including a Debian package from an earlier attempt
that did not pass the current checks. If that happens, inspect the exact draft
before retrying; do not publish it by hand or change an immutable release.

The existing Trusted Publisher must match `Living-Proof-Labs/livingproof-common`,
`publish-pypi.yml`, and the main-only `pypi` environment.

If a receiver fails, inspect the exact run and compare both public PyPI file
hashes to the verified GitHub release before retrying. If both are present
and equal, do not retry. If only one exists or a hash differs, investigate
rather than skipping existing files. If both are absent and the failure was
transient, rerun the failed job in the original receiver while its artifact
is retained. A rerun keeps the original workflow revision; if that revision
was faulty, the next ordinary verified release uses the fixed workflow.

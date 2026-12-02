# First public Python package release

This is the Common-only first slice of
[Guidelines #27](https://github.com/Living-Proof-Labs/collaboration-guidelines/issues/27).
After independent review and protected merge, an authorized operator runs
`publish-pypi.yml` from **main**. It publishes only the already-tested immutable
v1.0.51 wheel and source archive, with their reviewed SHA-256 and source commit.
It never rebuilds or publishes the Debian asset. No token secret is used.

The pending PyPI Trusted Publisher must match:

- Project: `livingproof-common` (normalized Python project name).
- Owner: `Living-Proof-Labs`.
- Repository: `livingproof-common`.
- Workflow filename: `publish-pypi.yml`.
- GitHub environment: `pypi`.

An authorized owner must confirm this registration and the environment's
main-only deployment protection before dispatch. Account registration alone is
not evidence that the Trusted Publisher matches. This PR does not create or
change either setting. The publication job alone requests an OIDC token; the
preparation job has read-only repository access. No PR event can publish.

Duplicate publication fails; there is no skip-existing or overwrite behavior.
If interrupted, inspect PyPI before any retry. After publication, independently
install `livingproof-common==1.0.51` from public PyPI in a fresh environment,
verify downloaded wheel/sdist hashes against the immutable GitHub release,
check installed version and source provenance, and record evidence in the issue.
The local smoke is not that public-index acceptance.

Future automatic releases are a separate slice using the same tested-artifact
boundary. This one-time workflow intentionally does not float to a newer release.
Reporter compatibility and downstream dependency updates remain separate.

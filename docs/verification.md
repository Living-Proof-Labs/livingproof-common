# Verification and preview evidence

## Initial inventory and bounded adoption

The initial repository had a Sphinx page, README usage examples, Git identity
regressions, wheel/source-archive tests and two installed fixture consumers.
It had no Markdown-rendered manual, explicit scenario inventory, browser checks,
or Pages deployment. Raw tests already published individual JUnit cases.

This adoption uses [collaboration-guidelines v7.8.2](https://github.com/Living-Proof-Labs/collaboration-guidelines/tree/v7.8.2).
It follows the [feature verification standard](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v7.8.2/docs/developer-interface.md#observable-behavior-and-feature-coverage)
and [manual standard](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v7.8.2/docs/tool-usability.md).
Zensical 0.0.73 follows the [reviewed root adoption](https://github.com/Living-Proof-Labs/livingproof/pull/16).
Repository Markdown is staged from an explicit allowlist. API signatures and
docstrings come from an installed candidate wheel, tasks from Task, and scenarios
from executed pytest cases. No product CLI, simulator or runtime behavior is added.

Five named scenarios cover seven collected cases: release/development identity,
three dirty-state forms, branch privacy, installed/source-archive provenance,
and two distinct installed consumers. Other existing regressions remain ordinary
pytest cases. These scenarios do not claim exhaustive feature coverage. Software
line coverage is a separate measured report, not robot capability or safety.

## Reproduce

```sh
task setup
task verify
task docs:test
```

Inside the prepared environment, use `task -t Taskfile.runtime.yml` for the same
task names. Browser checks run in the `documentation` compose service using the
pinned shared `browser-development` image, which provides Playwright Chromium and
browser system libraries without downloading a browser at build or test time.
`task -t Taskfile.runtime.yml docs:setup` installs only the locked browser test
dependencies (`--no-install-project --group docs-test`).

Download `common-manual-ubuntu-24.04-<attempt>-<version>` from the candidate workflow run;
previews,
browser results and screenshots expire after **14 days**. Extract the archive,
serve its parent over loopback HTTP, and visit `/docs/html/index.html`:

```sh
python -m http.server 8000 --bind 127.0.0.1
```

CI publishes individual library and browser JUnit cases in the job summary.
Build jobs use read-only tokens; dedicated Checks API publication is replaced by
individual cases in Actions summaries for both trusted branches and restricted forks. Raw library results/coverage retain the
existing 30-day diagnostic window; this is a local exception to the 14-day default.
Tests fail the job even if report generation or publication succeeds.

`artifacts/scenarios.json` records passed, failed, skipped and untested collected
cases. The generator rejects absent inventory or stale source. The manual links
these observed results and its exact commit, wheel digest and workflow run.
A deliberately failing `ci/reporting-failure` branch exercises failure reporting;
never interpret that fixture as a passing product run.

## Review limits and activation

Linux amd64 and arm64 remain library CI targets. Browser checks run Chromium on
Linux amd64, including mobile emulation; this does not establish real mobile,
Firefox, Safari, macOS or Windows behavior. Local checks validate assets, anchors,
search/opening a result, navigation, themes and version context under the project
base path. External links are checked separately.

Candidate artifacts identify the run attempt and selected version but are never
deployed. The public manual is rebuilt from the immutable published release's
exact tested wheel and checksum, then deployed only while its tag still points
to current main. If main advanced while the run was in flight, the deploy is skipped
and reported (expected and current main commits in the step summary) instead of
failing the run. Any other deploy failure still fails the run, but the release still
reaches PyPI either way, because the PyPI handoff depends only on the `release / release`
and `publish` jobs (see [PyPI publication](pypi-publication.md)). To retry Pages, run **Library verification and release** on
main with that existing tag; this path cannot publish packages or create tags.

Each documentation change requires independent artifact review and delivered verification.
After deployment, check the exact source commit, navigation, deep links, search,
theme switching and related manuals from the public URL and record the results on its pull request. The organization root owns the
documentation directory; repository Pages settings are outside this change.

## Recipe adoption scope

The manual implements the applicable [v7.8.2 recipe](https://github.com/Living-Proof-Labs/collaboration-guidelines/blob/v7.8.2/docs/documentation-recipe.md):
consumer installation/usage, installed API, generated host/prepared Task summaries,
existing scenarios and measured software line coverage, source identity, contribution,
help and license navigation. There is no library command interface or capability
contract to document. No established private security-reporting destination was
identified; this change does not invent one or add a Security link.

Current rendered manuals, the organization root and source-directory links are
intentional navigation exceptions. Guidance and executable dependency/download pins
remain exact. Reader navigation works without release-badge scripts or a dynamic
latest-release lookup. Historical manuals are not maintained.

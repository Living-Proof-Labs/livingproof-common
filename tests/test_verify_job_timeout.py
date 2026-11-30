# SPDX-License-Identifier: Apache-2.0
"""Part of #60: a hung step must not hold the verify job for GitHub's 6-hour default.

PR 63 run 46431292274's amd64 `task smoke` hung in apt for 77 minutes until Rivet cancelled
it. Normal verify jobs take 1.5-2.5 minutes (e.g. run 46416152957).
"""

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/verify.yml"


def _job(name):
    body = WORKFLOW.read_text().split("\njobs:\n", 1)[1]
    after = body.split(f"\n  {name}:\n", 1)[1]
    return re.split(r"^  (?=[\w-]+:\s*$)", after, flags=re.MULTILINE)[0]


def test_the_verify_job_has_a_bounded_timeout():
    match = re.search(r"^    timeout-minutes: (\d+)$", _job("verify"), flags=re.MULTILINE)
    assert match, "verify needs a job-level timeout-minutes"
    assert 10 <= int(match.group(1)) <= 30

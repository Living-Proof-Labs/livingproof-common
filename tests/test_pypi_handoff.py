# SPDX-License-Identifier: Apache-2.0
"""No-network tests for the binding between the GitHub release and its PyPI run."""

import pathlib
import re
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "tools"))

import pypi_handoff as handoff

SHA = "a" * 40
REPO_ID = "1463868453"
VERIFY_ID = "456"
ATTEMPT = "1"
VERIFY_PATH = f"actions/runs/{VERIFY_ID}/attempts/{ATTEMPT}"
VERIFY_JOBS = f"{VERIFY_PATH}/jobs?per_page=100"
RELAY_ID = "789"
TAG = "v1.0.54"


def job(name, conclusion="success", **extra):
    """A job record as GitHub reports it for the exact Verify attempt."""
    return {"name": name, "status": "completed", "conclusion": conclusion,
            "run_id": int(VERIFY_ID), "run_attempt": int(ATTEMPT), "head_sha": SHA, **extra}


class TestHandoff(unittest.TestCase):
    def publish(self):
        return self.jobs["jobs"][1]

    def release(self):
        return self.jobs["jobs"][0]

    def with_unrelated_failure(self):
        """The v1.0.69 shape: release and publish succeeded, the docs deploy failed."""
        self.verify["conclusion"] = "failure"
        self.jobs["jobs"].append(job("deploy-documentation", "failure"))
        self.jobs["total_count"] += 1

    def setUp(self):
        def run(run_id, path, event):
            return {
                "id": int(run_id),
                "head_sha": SHA,
                "head_branch": "main",
                "head_repository": {"full_name": handoff.REPO, "id": int(REPO_ID)},
                "path": path,
                "event": event,
                "status": "completed",
                "conclusion": "success",
            }

        self.verify = run(VERIFY_ID, handoff.VERIFY, "push")
        self.verify["run_attempt"] = int(ATTEMPT)
        self.relay = run(RELAY_ID, handoff.RELAY, "workflow_run")
        self.relay["display_title"] = (
            f"Common PyPI handoff @ {SHA} "
            f"(release verification {VERIFY_ID} attempt {ATTEMPT})"
        )
        self.jobs = {
            "total_count": 2,
            "jobs": [
                job("release / release"),
                {**job("publish"), "steps": [{"name": handoff.PUBLIC_ASSETS,
                                              "status": "completed", "conclusion": "success"}]},
            ],
        }
        self.later_verify = {**self.verify, "run_attempt": 2}
        self.later_jobs = {**self.jobs, "jobs": [j.copy() for j in self.jobs["jobs"]]}
        self.tags = TAG
        self.relay_on_source = handoff.RELAY
        self.calls = []

    def api(self, path):
        self.calls.append(path)
        return {
            VERIFY_PATH: self.verify,
            VERIFY_JOBS: self.jobs,
            f"actions/runs/{RELAY_ID}": self.relay,
            f"actions/runs/{VERIFY_ID}": self.later_verify,
            f"actions/runs/{VERIFY_ID}/jobs?filter=latest&per_page=100": self.later_jobs,
        }[path]

    def git(self, *args):
        if args == ("merge-base", "--is-ancestor", SHA, "HEAD"):
            return ""
        if args == ("ls-tree", "--name-only", SHA, "--", handoff.RELAY):
            return self.relay_on_source
        if args == ("tag", "--points-at", SHA):
            return self.tags
        self.assertEqual(args, ("rev-parse", "--verify", f"refs/tags/{self.tags}^{{commit}}"))
        return SHA

    def verify_receiver(self, tag=TAG):
        return handoff.authenticate(RELAY_ID, tag, SHA, REPO_ID, self.api, self.git)

    def discover(self):
        return handoff.discover(VERIFY_ID, ATTEMPT, SHA, REPO_ID, self.api, self.git)

    def test_success_is_bound_to_an_exact_completed_publish(self):
        self.assertEqual(self.discover(), TAG)
        self.relay.update(status="in_progress", conclusion=None)
        self.verify_receiver()
        self.assertIn(VERIFY_JOBS, self.calls)

    def test_successful_verify_with_no_release_does_not_queue(self):
        self.publish()["conclusion"] = "skipped"
        self.assertEqual(self.discover(), "")
        with self.assertRaisesRegex(ValueError, "publication was skipped"):
            self.verify_receiver()

    def test_receiver_checks_terminal_success_independently_of_the_relay(self):
        for invalid in (
            {"status": "in_progress", "conclusion": None},
            {"conclusion": "cancelled"},
            {"conclusion": "skipped"},
            {"conclusion": None},
            {"head_sha": "b" * 40},
            {"run_attempt": 2},
            {"event": "pull_request"},
            {"head_repository": {"full_name": "Fork/common", "id": int(REPO_ID)}},
            {"path": ".github/workflows/unrelated.yml"},
        ):
            with self.subTest(invalid=invalid):
                original = self.verify.copy()
                self.verify.update(invalid)
                with self.assertRaises(ValueError):
                    self.verify_receiver()
                self.verify = original

    def test_retry_still_accepts_original_success_after_later_failure(self):
        self.later_verify["conclusion"] = "failure"
        for later in self.later_jobs["jobs"]:
            later["conclusion"] = "failure"
        self.verify_receiver()
        self.assertEqual(self.calls, [f"actions/runs/{RELAY_ID}", VERIFY_PATH, VERIFY_JOBS])

    def test_retry_refuses_original_failure_of_a_required_job_even_after_later_success(self):
        self.with_unrelated_failure()
        self.publish()["conclusion"] = "failure"
        with self.assertRaisesRegex(ValueError, "publish job did not succeed"):
            self.verify_receiver()
        self.assertEqual(self.calls, [f"actions/runs/{RELAY_ID}", VERIFY_PATH, VERIFY_JOBS])

    def test_a_failed_unrelated_job_does_not_block_the_dispatch_or_the_receiver(self):
        self.with_unrelated_failure()
        self.assertEqual(self.discover(), TAG)
        self.relay.update(status="in_progress", conclusion=None)
        self.verify_receiver()

    def test_a_failed_run_whose_publish_was_skipped_queues_nothing(self):
        self.with_unrelated_failure()
        self.publish()["conclusion"] = "skipped"
        self.assertEqual(self.discover(), "")
        with self.assertRaisesRegex(ValueError, "publication was skipped"):
            self.verify_receiver()

    def test_every_required_job_must_have_succeeded_even_when_the_run_failed(self):
        for label, change in {
            "release failed": lambda: self.release().update(conclusion="failure"),
            "release skipped": lambda: self.release().update(conclusion="skipped"),
            "release missing": lambda: self.jobs["jobs"].pop(0),
            "release unfinished": lambda: self.release().update(
                status="in_progress", conclusion=None),
            "release twice": lambda: self.jobs["jobs"].append(job("release / release")),
            "publish failed": lambda: self.publish().update(conclusion="failure"),
            "publish missing": lambda: self.jobs["jobs"].pop(1),
            "publish twice": lambda: self.jobs["jobs"].append(job("publish")),
            "release from another attempt": lambda: self.release().update(run_attempt=2),
            "release from another commit": lambda: self.release().update(head_sha="b" * 40),
            "release from another run": lambda: self.release().update(run_id=9),
        }.items():
            with self.subTest(label):
                self.setUp()
                self.with_unrelated_failure()
                change()
                self.jobs["total_count"] = len(self.jobs["jobs"])
                with self.assertRaises(ValueError):
                    self.discover()
                with self.assertRaises(ValueError):
                    self.verify_receiver()

    def test_required_jobs_are_matched_by_exact_name(self):
        self.with_unrelated_failure()
        for name in ("release", "Release / Release", "release / release ", "release-docs"):
            with self.subTest(name=name):
                self.release()["name"] = name
                with self.assertRaises(ValueError):
                    self.discover()
                self.release()["name"] = "release / release"
        self.assertEqual(self.discover(), TAG)

    def test_receiver_refuses_an_unrelated_relay(self):
        for invalid in (
            {"event": "push"},
            {"path": handoff.VERIFY},
            {"display_title": f"Common PyPI handoff @ {SHA} (release verification {VERIFY_ID})"},
            {
                "display_title": f"Common PyPI handoff @ {'b' * 40} "
                f"(release verification {VERIFY_ID} attempt {ATTEMPT})",
            },
            {"head_repository": {"full_name": handoff.REPO, "id": 56}},
        ):
            with self.subTest(invalid=invalid):
                original = self.relay.copy()
                self.relay.update(invalid)
                with self.assertRaises(ValueError):
                    self.verify_receiver()
                self.relay = original

    def test_receiver_refuses_bad_tag_and_ambiguous_source_tags(self):
        with self.assertRaisesRegex(ValueError, "wrong release tag"):
            self.verify_receiver("v1.0.55")
        with self.assertRaisesRegex(ValueError, "Invalid published release"):
            self.verify_receiver("v1.0.54-rc.1")
        self.tags = f"{TAG}\nv1.0.55"
        with self.assertRaisesRegex(ValueError, "one stable release tag"):
            self.verify_receiver()

    def test_historical_releases_are_not_backfilled_or_republished(self):
        for tag in ("v1.0.51", "v1.0.52", "v1.0.53"):
            with self.subTest(tag=tag):
                self.tags = tag
                self.assertEqual(self.discover(), "")
                with self.assertRaisesRegex(ValueError, "Invalid published release"):
                    self.verify_receiver(tag)

    def test_main_verification_started_before_enrollment_cannot_backfill(self):
        self.relay_on_source = ""
        self.assertEqual(self.discover(), "")
        with self.assertRaisesRegex(ValueError, "predates"):
            self.verify_receiver()

    def test_asset_proof_has_to_belong_to_that_job_and_attempt(self):
        publisher = self.publish()
        for invalid in ({"run_attempt": 2}, {"head_sha": "b" * 40}, {"run_id": 9},
                        {"steps": []},
                        {"steps": [{**publisher["steps"][0], "conclusion": "skipped"}]}):
            with self.subTest(invalid=invalid):
                self.jobs["jobs"][1] = {**publisher, **invalid}
                with self.assertRaises(ValueError):
                    self.verify_receiver()

    def test_receiver_refuses_missing_or_incomplete_publish_jobs(self):
        for jobs in (
            {"total_count": 0, "jobs": []},
            {"total_count": 3, "jobs": self.jobs["jobs"]},
            {"total_count": 1, "jobs": [{"name": "publish", "status": "in_progress"}]},
        ):
            with self.subTest(jobs=jobs):
                self.jobs = jobs
                with self.assertRaises(ValueError):
                    self.verify_receiver()


class TestSenderWorkflow(unittest.TestCase):
    """Text checks of dispatch-pypi.yml.

    Flagged: these read workflow text because GitHub evaluates the `if` and the action inputs, so
    no local run can exercise them. Each checks one fact the Python tests cannot see.
    """

    TEXT = (pathlib.Path(__file__).parents[1] / ".github/workflows/dispatch-pypi.yml").read_text()

    def test_sender_requires_the_same_jobs_the_receiver_checks(self):
        found = re.search(r"^\s+required-jobs:\s*(.+?)\s*$", self.TEXT, re.MULTILINE)
        self.assertIsNotNone(found, "the dispatch step must pass required-jobs")
        names = tuple(name.strip() for name in found.group(1).split(","))
        self.assertEqual(names, handoff.REQUIRED_JOBS)

    def test_sender_admits_failed_verify_runs_but_never_cancelled_or_skipped(self):
        condition = re.search(r"^  identify:\n    if: >-\n((?:      .*\n)+)", self.TEXT, re.MULTILINE)
        self.assertIsNotNone(condition)
        conclusions = set(re.findall(r"workflow_run\.conclusion == '(\w+)'", condition.group(1)))
        self.assertEqual(conclusions, handoff.VERIFY_CONCLUSIONS)

    def test_the_shared_action_is_a_release_that_has_required_jobs(self):
        # required-jobs arrived in collaboration-guidelines v9.19.0. An older pin ignores
        # the input (with a warning) and keeps requiring a successful run.
        tag = re.search(
            r"dispatch-pypi@[0-9a-f]{40} # v(\d+)\.(\d+)\.(\d+)\s*$", self.TEXT, re.MULTILINE
        )
        self.assertIsNotNone(tag)
        self.assertGreaterEqual(tuple(map(int, tag.groups())), (9, 19, 0))


if __name__ == "__main__":
    unittest.main()

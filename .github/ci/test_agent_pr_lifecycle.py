"""Verify the approval and CI gates before GitHub API mutations."""
import copy
import importlib
import unittest
from unittest.mock import patch

lifecycle = importlib.import_module("agent-pr-lifecycle")
APP = "guiced-agent"
HEAD = "a" * 40
BASE = "b" * 40


def pull_request():
    repo = {"full_name": lifecycle.REPO}
    return {
        "number": 14,
        "title": "[Guiced agent] Verify fixtures",
        "user": {"login": f"{APP}[bot]"},
        "state": "open",
        "draft": False,
        "mergeable": True,
        "mergeable_state": "clean",
        "head": {"repo": repo.copy(), "ref": "gh-aw/fixtures", "sha": HEAD},
        "base": {"repo": repo.copy(), "ref": "master", "sha": BASE},
    }


def review(login, state="APPROVED", head=HEAD, ident=1):
    user = {"login": login}
    if login == "GedMarc":
        user["id"] = lifecycle.APPROVER_ID
    return {"id": ident, "user": user, "state": state, "commit_id": head}


def master_ci(**overrides):
    return {
        "id": 1,
        "path": lifecycle.CI,
        "status": "completed",
        "conclusion": "success",
        "event": "push",
        "head_repository": {"full_name": lifecycle.REPO},
        "head_branch": lifecycle.BASE,
        "head_sha": BASE,
        **overrides,
    }


class AgentLifecycleTest(unittest.TestCase):
    def test_eligibility_is_bound_to_the_app_and_repository(self):
        pr = pull_request()
        self.assertTrue(lifecycle.eligible(pr, APP))
        for field, value in [
            ("title", "Verify fixtures"),
            ("user", {"login": "another-user"}),
            ("head", {**pr["head"], "repo": {"full_name": "JWebMP/Examples"}}),
            ("draft", True),
        ]:
            with self.subTest(field=field):
                self.assertFalse(lifecycle.eligible({**pr, field: value}, APP))

    def test_approval_must_be_from_gedmarc_on_the_current_head(self):
        pr = pull_request()
        authorized = lambda login, _: login in {f"{APP}[bot]", "GedMarc", "bob"}
        self.assertFalse(lifecycle.approval(pr, [review(f"{APP}[bot]")], authorized))
        self.assertFalse(lifecycle.approval(pr, [review("GedMarc", head=BASE)], authorized))
        self.assertFalse(lifecycle.approval(pr, [review("outsider")], authorized))
        self.assertFalse(lifecycle.approval(pr, [review("bob")], authorized))
        self.assertFalse(lifecycle.approval(pr, [
            review("GedMarc"), review("bob", "CHANGES_REQUESTED", ident=2),
        ], authorized))
        self.assertTrue(lifecycle.approval(pr, [
            review("GedMarc"), review("bob", "COMMENTED", ident=2),
        ], authorized))

    def test_requests_approval_recommendation_once_per_revision(self):
        marker = f"<!-- guiced-codex-review:{HEAD} -->"
        comment = {"body": marker, "user": {"login": f"{APP}[bot]"}}
        with patch.object(lifecycle, "api", side_effect=[[], None, [comment]]) as api:
            for _ in range(2):
                lifecycle.request_review(pull_request(), "token", APP)
        writes = [call.kwargs["body"]["body"] for call in api.call_args_list
                  if call.kwargs.get("method") == "POST"]
        self.assertEqual(len(writes), 1)
        self.assertTrue(writes[0].startswith("@codex review"))
        self.assertIn("recommend approval", writes[0])
        self.assertIn(marker, writes[0])

    def test_workflow_proof_is_current_and_latest(self):
        run = {
            "id": 1,
            "path": lifecycle.CI,
            "status": "completed",
            "conclusion": "success",
            "event": "pull_request",
            "head_repository": {"full_name": lifecycle.REPO},
            "head_sha": HEAD,
            "display_title": f"Guiced agent CI PR #14 head {HEAD} base {BASE}",
            "pull_requests": [],
        }
        valid_checks = {"total_count": 1, "check_runs": [{"status": "completed", "conclusion": "success"}]}
        with patch.object(lifecycle, "api", side_effect=[
            {"workflow_runs": [run]}, valid_checks, {"total_count": 0},
        ]):
            self.assertTrue(lifecycle.current_pr_ci(pull_request()))
        with patch.object(lifecycle, "api", return_value={
            "workflow_runs": [run, {**run, "id": 2, "conclusion": "failure"}],
        }):
            self.assertFalse(lifecycle.current_pr_ci(pull_request()))
        stale = copy.deepcopy(pull_request())
        stale["base"]["sha"] = "c" * 40
        with patch.object(lifecycle, "api", return_value={"workflow_runs": [run]}):
            self.assertFalse(lifecycle.current_pr_ci(stale))
        with patch.object(lifecycle, "api", side_effect=[
            {"workflow_runs": [run]},
            {"total_count": 1, "check_runs": [{"status": "in_progress"}]},
            {"total_count": 0},
        ]):
            self.assertFalse(lifecycle.current_pr_ci(pull_request()))

    def test_merge_uses_exact_head_after_final_base_verification(self):
        pr = pull_request()
        resolved = {"reviewDecision": "APPROVED", "reviewThreads": {"nodes": [{"isResolved": True}]}}
        for current_base in (HEAD, BASE):
            with (
                self.subTest(current_base=current_base),
                patch.object(lifecycle, "branch_gate", return_value=True),
                patch.object(lifecycle, "api", side_effect=[
                    [pr], pr, [review("GedMarc")], pr, {"merged": True},
                ]) as api,
                patch.object(lifecycle, "threads", return_value=resolved),
                patch.object(lifecycle, "request_review"),
                patch.object(lifecycle, "current_pr_ci", return_value=True),
                patch.object(lifecycle, "approved_reviewer", return_value=True),
                patch.object(lifecycle, "base_head", return_value=current_base),
            ):
                lifecycle.reconcile("token", APP)
                writes = [call for call in api.call_args_list if call.kwargs.get("method")]
                if current_base == BASE:
                    self.assertEqual(len(writes), 1)
                    self.assertEqual(writes[0].kwargs["body"]["sha"], HEAD)
                else:
                    self.assertEqual(writes, [])

    @patch.object(lifecycle, "branch_gate", return_value=True)
    @patch.object(lifecycle, "base_head", return_value=BASE)
    def test_pickup_finds_current_ci_before_the_filtered_index(self, _head, _gate):
        unrelated = [
            master_ci(id=2, event="pull_request"),
            master_ci(id=3, head_branch="other"),
            master_ci(id=4, head_sha=HEAD),
        ]
        with patch.object(lifecycle, "api", side_effect=[
            {"workflow_runs": [*unrelated, master_ci()]}, [],
        ]) as api:
            self.assertTrue(lifecycle.pickup_allowed(APP))
            self.assertTrue(api.call_args_list[0].args[0].endswith("/runs?per_page=30"))
            self.assertTrue(api.call_args_list[1].kwargs["pages"])

        with patch.object(lifecycle, "api", side_effect=[
            {"workflow_runs": unrelated}, {"workflow_runs": [master_ci()]}, [pull_request()],
        ]) as api:
            self.assertFalse(lifecycle.pickup_allowed(APP))
            self.assertIn(f"head_sha={BASE}", api.call_args_list[1].args[0])

    @patch.object(lifecycle, "branch_gate", return_value=True)
    @patch.object(lifecycle, "base_head", return_value=BASE)
    def test_pickup_rejects_newer_failed_ci_for_the_same_head(self, _head, _gate):
        with patch.object(lifecycle, "api", return_value={
            "workflow_runs": [master_ci(), master_ci(id=2, conclusion="failure")],
        }) as api:
            self.assertFalse(lifecycle.pickup_allowed(APP))
            self.assertEqual(api.call_count, 1)

    def test_missing_repository_rule_blocks_reconciliation(self):
        with patch.object(lifecycle, "api", return_value=[]) as api:
            with self.assertRaises(SystemExit):
                lifecycle.reconcile("token", APP)
            api.assert_called_once_with(f"repos/{lifecycle.REPO}/rules/branches/master")

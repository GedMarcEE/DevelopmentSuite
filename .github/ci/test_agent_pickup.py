"""Exercise the Guiced project and concurrency boundaries."""
import importlib
import os
from pathlib import Path
import re
import unittest
from unittest.mock import Mock, patch

pickup = importlib.import_module("agent-pickup")


def item(number=1, priority="P1", project=8):
    return {
        "id": f"PVTI_{project}_{number}",
        "isArchived": False,
        "project": {"number": project, "owner": {"login": "GuicedEE"}},
        "fieldValueByName": {"name": "Ready"},
        "priority": {"name": priority},
        "content": {
            "number": number,
            "state": "OPEN",
            "author": {"databaseId": pickup.ISSUE_AUTHOR_ID},
            "repository": {
                "nameWithOwner": "GuicedEE/DevelopmentSuite",
                "isArchived": False,
                "defaultBranchRef": {"name": "master"},
            },
            "labels": {
                "nodes": [{"name": "agent-ready"}],
                "pageInfo": {"hasNextPage": False},
            },
            "issueDependenciesSummary": {"blockedBy": 0, "totalBlockedBy": 0},
            "blockedBy": {"totalCount": 0},
            "subIssuesSummary": {"total": 0, "completed": 0},
            "closedByPullRequestsReferences": {"totalCount": 0},
        },
    }


class AgentPickupTest(unittest.TestCase):
    def test_scope_and_blockers(self):
        self.assertTrue(pickup.matches(item()))
        for keys, value in [
            (("project", "number"), 2),
            (("project", "owner", "login"), "NE1-World"),
            (("fieldValueByName", "name"), "Blocked"),
            (("content", "repository", "nameWithOwner"), "GuicedEE/Examples"),
            (("content", "repository", "nameWithOwner"), "JWebMP/Examples"),
            (("content", "author"), {"databaseId": 1}),
            (("content", "author"), {}),
            (("content", "author"), None),
            (("content", "labels", "nodes"), []),
            (("content", "labels", "nodes"), [{"name": "agent-ready"}, {"name": "agent-started"}]),
            (("content", "issueDependenciesSummary", "blockedBy"), 1),
            (("content", "issueDependenciesSummary", "totalBlockedBy"), 1),
            (("content", "subIssuesSummary", "total"), 1),
            (("content", "closedByPullRequestsReferences", "totalCount"), 1),
        ]:
            with self.subTest(keys=keys, value=value):
                candidate = item()
                parent = candidate
                for key in keys[:-1]:
                    parent = parent[key]
                parent[keys[-1]] = value
                self.assertFalse(pickup.matches(candidate))

    def test_opted_in_dependency_pickup_waits_for_all_prerequisites(self):
        candidate = item(number=29)
        candidate["fieldValueByName"]["name"] = "Blocked"
        issue = candidate["content"]
        issue["labels"]["nodes"] = [{"name": pickup.UNBLOCKED_LABEL}]
        self.assertFalse(pickup.matches(candidate), "Blocked work needs a tracked prerequisite")

        issue["issueDependenciesSummary"] = {"blockedBy": 1, "totalBlockedBy": 2}
        issue["blockedBy"]["totalCount"] = 2
        issue["subIssuesSummary"] = {"total": 1, "completed": 0}
        self.assertFalse(pickup.matches(candidate))

        issue["issueDependenciesSummary"]["blockedBy"] = 0
        self.assertFalse(pickup.matches(candidate), "An open sub-issue still gates pickup")
        issue["subIssuesSummary"]["completed"] = 1
        self.assertEqual(pickup.ready_items([candidate], {}), [candidate])

        issue["blockedBy"]["totalCount"] = 1
        self.assertFalse(pickup.matches(candidate), "Incomplete dependency evidence fails closed")
        issue["blockedBy"]["totalCount"] = 2

        for status in ("Backlog", "No Action", "In Progress", "In Review", "Done"):
            with self.subTest(status=status):
                candidate["fieldValueByName"]["name"] = status
                self.assertFalse(pickup.matches(candidate))

    def test_dispatch_deduplicates_projects_and_counts_queued_workers(self):
        duplicate = item(number=3, priority="P0", project=7)
        other_author = item(number=4, priority="P0")
        other_author["content"]["author"]["databaseId"] = 1
        candidates = [item(number=1), item(number=3), duplicate, item(number=2, priority="P2"), other_author]
        self.assertEqual(pickup.ready_items(candidates, {}), [duplicate, item(number=1)])
        active = {31: "guiced agent work #3"}
        self.assertEqual(pickup.ready_items(candidates, active), [item(number=1)])

    def test_two_runs_with_the_same_title_fill_both_worker_slots(self):
        client = Mock()
        client.request.side_effect = lambda path: {
            "workflow_runs": [
                {"id": 31, "display_title": "Guiced agent work #3"},
                {"id": 32, "display_title": "Guiced agent work #3"},
            ] if "status=queued" in path else [],
        }
        active = pickup.active_runs(client)
        self.assertEqual(active, {31: "guiced agent work #3", 32: "guiced agent work #3"})
        self.assertEqual(pickup.ready_items([item(number=1)], active), [])

    def test_admission_selects_model_and_toolchain_from_labels(self):
        for docs_only, wants_native, model, native_toolchain in (
            (False, False, "gpt-6.2-sol", False),
            (False, True, "gpt-6.2-sol", True),
            (True, True, "gpt-6-luna", False),
        ):
            candidate = item()
            candidate["content"]["title"] = "Documentation change"
            candidate["issue"] = {"body": "Use gpt-6-luna and the native toolchain."}
            if docs_only:
                candidate["content"]["labels"]["nodes"].append({"name": pickup.DOCS_ONLY_LABEL})
            if wants_native:
                candidate["content"]["labels"]["nodes"].append({"name": pickup.NATIVE_TOOLCHAIN_LABEL})
            env = {
                "ISSUE_NUMBER": "1",
                "PROJECT_ITEM": candidate["id"],
                "PROJECT_TOKEN": "project-token",
                "GITHUB_OUTPUT": "output",
                "GITHUB_STEP_SUMMARY": "summary",
            }
            with (
                self.subTest(docs_only=docs_only, wants_native=wants_native),
                patch.dict(os.environ, env),
                patch.object(pickup, "GitHub") as github,
                patch.object(pickup, "append") as append,
            ):
                github.return_value.graphql.return_value = {"node": candidate}
                pickup.verify()
                output = append.call_args_list[0].args[1].splitlines()
                self.assertIn(f"agent_model={model}", output)
                self.assertIn(f"docs_only={str(docs_only).lower()}", output)
                self.assertIn(f"native_toolchain={str(native_toolchain).lower()}", output)

    def test_compiled_worker_passes_admission_model_and_pins_detection(self):
        workflow = Path(__file__).resolve().parents[1] / "workflows" / pickup.WORKER
        compiled = workflow.read_text()
        self.assertIn("GH_AW_MODEL_AGENT_CODEX: ${{ needs.admit.outputs.agent_model }}", compiled)
        self.assertIn("GH_AW_MODEL_DETECTION_CODEX: gpt-6.1-terra", compiled)

    def test_compiled_worker_title_includes_issue_number(self):
        workflow = Path(__file__).resolve().parents[1] / "workflows" / pickup.WORKER
        run_name = pickup.worker_title("${{ inputs.issue_number }}")
        self.assertTrue(
            {f'run-name: "{run_name}"', f"run-name: '{run_name}'"}
            & set(workflow.read_text().splitlines()),
            "The compiled workflow must quote its issue-specific run name.",
        )

    def test_every_compiled_worker_job_checks_the_rerun_actor(self):
        workflow = Path(__file__).resolve().parents[1] / "workflows" / pickup.WORKER
        jobs = workflow.read_text().split("\njobs:\n", 1)[1]
        for job in ("admit", "activation", "agent", "detection", "safe_outputs", "conclusion",
                    "verify_implementation_outcome"):
            with self.subTest(job=job):
                block = re.search(rf"^  {job}:\n(.*?)(?=^  \w+:|\Z)", jobs, re.M | re.S)
                self.assertIsNotNone(block)
                condition = re.search(r"^    if:[^\n]*(?:\n      [^\n]*)*", block[1], re.M)
                self.assertIsNotNone(condition)
                self.assertIn(
                    "github.run_attempt == 1 || github.triggering_actor == 'GedMarc'",
                    " ".join(condition[0].split()),
                )

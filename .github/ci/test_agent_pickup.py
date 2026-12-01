"""Exercise the Guiced project and concurrency boundaries."""
import importlib
import unittest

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

    def test_dispatch_deduplicates_projects_and_counts_queued_workers(self):
        duplicate = item(number=3, priority="P0", project=7)
        candidates = [item(number=1), item(number=3), duplicate, item(number=2, priority="P2")]
        self.assertEqual(pickup.ready_items(candidates, set()), [duplicate, item(number=1)])
        self.assertEqual(pickup.ready_items(candidates, {"guiced agent work #3"}), [item(number=1)])
        self.assertEqual(pickup.ready_items(candidates, {"guiced agent work #3", "guiced agent work #4"}), [])

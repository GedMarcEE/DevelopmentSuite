"""Select and claim explicitly authorized GuicedEE project work."""

import json
import os
import re
import sys
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


OWNER = "GuicedEE"
REPOSITORY = f"{OWNER}/DevelopmentSuite"
BASE = "master"
ISSUE_AUTHOR_ID = 5367513  # GedMarc
PROJECTS = (7, 8, 9)
WORKER = "agent-issue-worker.lock.yml"
READY_LABEL = "agent-ready"
UNBLOCKED_LABEL = "agent-when-unblocked"
DOCS_ONLY_LABEL = "agent-docs-only"
NATIVE_TOOLCHAIN_LABEL = "agent-native-toolchain"
CLAIM_LABEL = "agent-started"
MAX_WORKERS = 2
ACTIVE_STATES = {"queued", "in_progress", "waiting", "requested", "pending"}
ITEM_PATTERN = re.compile(r"PVTI_[A-Za-z0-9_-]+")
ITEM_FIELDS = """
  id
  isArchived
  project { number owner { ... on Organization { login } } }
  fieldValueByName(name: "Status") {
    ... on ProjectV2ItemFieldSingleSelectValue { name }
  }
  priority: fieldValueByName(name: "Priority") {
    ... on ProjectV2ItemFieldSingleSelectValue { name }
  }
  content {
    ... on Issue {
      number state title
      author { ... on User { databaseId } }
      repository { nameWithOwner isArchived defaultBranchRef { name } }
      labels(first: 100) { nodes { name } pageInfo { hasNextPage } }
      issueDependenciesSummary { blockedBy totalBlockedBy }
      blockedBy(first: 1) { totalCount }
      subIssuesSummary { total completed }
      closedByPullRequestsReferences(first: 1, includeClosedPrs: false) { totalCount }
    }
  }
"""
LIST = f"""
query($project: Int!, $cursor: String) {{
  organization(login: "{OWNER}") {{
    projectV2(number: $project) {{
      items(first: 50, after: $cursor) {{
        nodes {{ {ITEM_FIELDS} }}
        pageInfo {{ hasNextPage endCursor }}
      }}
    }}
  }}
}}
"""
GET = f"""
query($id: ID!) {{
  node(id: $id) {{
    ... on ProjectV2Item {{
      {ITEM_FIELDS}
      issue: content {{ ... on Issue {{ body }} }}
    }}
  }}
}}
"""


class ApiError(RuntimeError):
    def __init__(self, status):
        super().__init__(f"GitHub API request failed with HTTP {status}.")
        self.status = status


class GitHub:
    def __init__(self, token):
        if not token:
            raise ValueError("Required GitHub credentials are unavailable.")
        self.token = token
        self.api = os.environ.get("GITHUB_API_URL", "https://api.github.com")

    def request(self, path, body=None, method=None):
        request = Request(
            self.api + path,
            data=None if body is None else json.dumps(body).encode(),
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": "Bearer " + self.token,
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2026-03-10",
            },
        )
        try:
            with urlopen(request, timeout=20) as response:
                if response.status == 204:
                    return None
                return json.load(response)
        except HTTPError as error:
            raise ApiError(error.code) from None

    def graphql(self, query, **variables):
        result = self.request("/graphql", {"query": query, "variables": variables})
        if result.get("errors"):
            details = set()
            for error in result["errors"]:
                kind = error.get("type", "UNKNOWN")
                path = ".".join(part for part in error.get("path", [])
                                if isinstance(part, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", part))
                details.add(f"{kind if re.fullmatch(r'[A-Z_]+', kind) else 'UNKNOWN'} at {path or 'query'}")
            raise RuntimeError("GitHub rejected the project request: " + ", ".join(sorted(details)))
        return result["data"]


def matches(item):
    """A missing fetch or unresolved dependency never admits work."""
    if not item or item["isArchived"]:
        return False
    project = item["project"]
    if project["owner"].get("login", "").casefold() != OWNER.casefold() or project["number"] not in PROJECTS:
        return False
    issue = item["content"]
    if not issue or issue.get("state") != "OPEN":
        return False
    if (issue.get("author") or {}).get("databaseId") != ISSUE_AUTHOR_ID:
        return False
    repo = issue["repository"]
    if (repo["isArchived"] or repo["nameWithOwner"].casefold() != REPOSITORY.casefold()
            or (repo["defaultBranchRef"] or {}).get("name") != BASE):
        return False
    issue_labels = labels(issue)
    deps = issue["issueDependenciesSummary"]
    children = issue["subIssuesSummary"]
    status = (item["fieldValueByName"] or {}).get("name")
    ready = status == "Ready" and READY_LABEL in issue_labels
    after_prerequisites = (
        status in {"Ready", "Blocked"} and UNBLOCKED_LABEL in issue_labels
        and (deps["totalBlockedBy"] > 0 or children["total"] > 0)
    )
    return (
        not issue["labels"]["pageInfo"]["hasNextPage"]
        and (ready or after_prerequisites) and CLAIM_LABEL not in issue_labels
        and "kind: operations" not in issue_labels
        and deps["blockedBy"] == 0 and issue["blockedBy"]["totalCount"] == deps["totalBlockedBy"]
        and children["total"] == children["completed"]
        and issue["closedByPullRequestsReferences"]["totalCount"] == 0
    )


def labels(issue):
    return {label["name"].casefold() for label in issue["labels"]["nodes"]}


def all_items(client):
    for project in PROJECTS:
        cursor = None
        while True:
            board = client.graphql(LIST, project=project, cursor=cursor)["organization"]["projectV2"]
            if board is None:
                raise RuntimeError(f"GuicedEE project {project} is unavailable to the GitHub App.")
            connection = board["items"]
            yield from connection["nodes"]
            page = connection["pageInfo"]
            if not page["hasNextPage"]:
                break
            if not page["endCursor"] or page["endCursor"] == cursor:
                raise RuntimeError("Project pagination did not advance.")
            cursor = page["endCursor"]


def worker_title(number):
    return f"Guiced agent work #{number}"


def ready_items(items, active_workers):
    active_titles = set(active_workers.values())

    def sort_key(item):
        priority = (item["priority"] or {}).get("name")
        issue = item["content"]
        return ({"P0": 0, "P1": 1, "P2": 2, "P3": 3}.get(priority, 4),
                issue["number"])

    candidates = {}
    for item in items:
        if matches(item):
            number = item["content"]["number"]
            if worker_title(number).casefold() not in active_titles:
                if number not in candidates or sort_key(item) < sort_key(candidates[number]):
                    candidates[number] = item
    return sorted(candidates.values(), key=sort_key)[:max(0, MAX_WORKERS - len(active_workers))]


def active_runs(client):
    path = f"/repos/{REPOSITORY}/actions/workflows/{WORKER}/runs"
    active = {}
    for status in ACTIVE_STATES:
        page = 1
        while True:
            runs = client.request(path + "?" + urlencode({
                "branch": BASE, "status": status, "per_page": 100, "page": page,
            }))["workflow_runs"]
            active.update({run["id"]: run["display_title"].casefold() for run in runs})
            if len(runs) < 100:
                break
            page += 1
    return active


def append(path, text):
    with open(path, "a", encoding="utf-8") as file:
        file.write(text)


def dispatch():
    project = GitHub(os.environ["PROJECT_TOKEN"])
    actions = GitHub(os.environ["DISPATCH_TOKEN"])
    candidates = ready_items(all_items(project), active_runs(actions))
    summary = os.environ["GITHUB_STEP_SUMMARY"]
    append(summary, "## GuicedEE agent pickup\n\n")
    for item in candidates:
        issue = item["content"]
        started = actions.request(f"/repos/{REPOSITORY}/actions/workflows/{WORKER}/dispatches", {
            "ref": BASE,
            "inputs": {"issue_number": str(issue["number"]), "project_item": item["id"]},
        })
        if not started or not isinstance(started.get("workflow_run_id"), int):
            raise RuntimeError("GitHub did not return a worker run ID.")
        run_id = started["workflow_run_id"]
        append(summary, f"- [Started DevelopmentSuite#{issue['number']}](https://github.com/{REPOSITORY}/actions/runs/{run_id})\n")
    if not candidates:
        append(summary, "No eligible issues fit the available worker slots.\n")


def validate_inputs():
    number = os.environ["ISSUE_NUMBER"]
    item_id = os.environ["PROJECT_ITEM"]
    if not re.fullmatch(r"[1-9][0-9]{0,8}", number) or not ITEM_PATTERN.fullmatch(item_id):
        raise ValueError("Invalid issue number or project item.")
    return int(number), item_id


def verify():
    number, item_id = validate_inputs()
    project = GitHub(os.environ["PROJECT_TOKEN"])
    item = project.graphql(GET, id=item_id)["node"]
    verified = matches(item) and item["content"]["number"] == number
    if verified:
        issue = item["content"]
        body = item["issue"]["body"] or ""
        # The compiler escapes these job outputs when it renders the agent prompt.
        # Serialize into one line so issue text cannot emit workflow outputs.
        context = json.dumps({"issue": f"{REPOSITORY}#{number}",
                              "title": issue["title"][:300], "body": body[:16000]}, ensure_ascii=True)
        issue_labels = labels(issue)
        requires_pr = "true" if "kind: implementation" in issue_labels else "false"
        docs_only = DOCS_ONLY_LABEL in issue_labels
        native_toolchain = NATIVE_TOOLCHAIN_LABEL in issue_labels and not docs_only
        agent_model = "gpt-6-luna" if docs_only else "gpt-6.2-sol"
        append(os.environ["GITHUB_OUTPUT"],
               f"eligible=true\nrequires_pr={requires_pr}\ncontext={context}\n"
               f"docs_only={str(docs_only).lower()}\nagent_model={agent_model}\n"
               f"native_toolchain={str(native_toolchain).lower()}\n")
        append(os.environ["GITHUB_STEP_SUMMARY"], f"Admitted {REPOSITORY}#{number} with {agent_model}.\n")
    else:
        append(os.environ["GITHUB_STEP_SUMMARY"], "The issue is no longer eligible for this worker.\n")
        append(os.environ["GITHUB_OUTPUT"], "eligible=false\n")


def add_label(client, number, label, color, description):
    path = f"/repos/{REPOSITORY}"
    try:
        client.request(f"{path}/labels/{label}")
    except ApiError as error:
        if error.status != 404:
            raise
        try:
            client.request(f"{path}/labels", {
                "name": label, "color": color, "description": description,
            })
        except ApiError as creation_error:
            if creation_error.status != 422:
                raise
            client.request(f"{path}/labels/{label}")
    client.request(f"{path}/issues/{number}/labels", {"labels": [label]})


def claim():
    number, _ = validate_inputs()
    client = GitHub(os.environ["CLAIM_TOKEN"])
    add_label(client, number, CLAIM_LABEL, "8250df",
              "Agent pickup started. Remove to requeue intentionally.")
    append(os.environ["GITHUB_STEP_SUMMARY"],
           f"Claimed {REPOSITORY}#{number} for this Codex run.\n")


if __name__ == "__main__":
    try:
        {
            "dispatch": dispatch, "validate": validate_inputs, "verify": verify, "claim": claim,
        }[sys.argv[1]]()
    except (ValueError, RuntimeError, OSError) as error:
        sys.exit(str(error))

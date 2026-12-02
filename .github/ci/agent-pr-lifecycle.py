"""Re-review and merge eligible PRs from trusted GitHub events."""
import json
import os
import re
import subprocess
import sys
from urllib.parse import urlencode


REPO = "GuicedEE/DevelopmentSuite"
BASE = "master"
APPROVER_ID = 5367513  # GedMarc
CI_FILE = "guiced-agent-ci.yml"
CI = f".github/workflows/{CI_FILE}"
TITLE_PREFIX = "[Guiced agent] "
REQUIRED_CHECK = "Guiced agent workflow checks"
SHA = re.compile(r"[0-9a-f]{40}")
THREADS = """
query($number: Int!) {
  repository(owner: "GuicedEE", name: "DevelopmentSuite") {
    pullRequest(number: $number) {
      headRefOid
      reviewDecision
      reviewThreads(first: 100) {
        nodes { isResolved }
        pageInfo { hasNextPage }
      }
    }
  }
}
"""


def api(path, *, token=None, pages=False, method=None, body=None):
    command = ["gh", "api"]
    if pages:
        command += ["--paginate", "--slurp"]
    if method:
        command += ["--method", method]
    if body is not None:
        command += ["--input", "-"]
    result = subprocess.run(
        [*command, path], check=True, capture_output=True, text=True,
        input=json.dumps(body) if body is not None else None,
        env={**os.environ, "GH_TOKEN": token or os.environ["GH_TOKEN"]},
        timeout=45,
    )
    data = json.loads(result.stdout) if result.stdout else None
    return [row for page in data for row in page] if pages else data


def eligible(pr, app_slug):
    head, base = pr["head"], pr["base"]
    return (
        pr["state"] == "open" and not pr["draft"]
        and base["ref"] == BASE
        and all(ref["repo"] and ref["repo"]["full_name"] == REPO for ref in (head, base))
        and pr["user"]["login"] == f"{app_slug}[bot]"
        and pr["title"].startswith(TITLE_PREFIX)
        and bool(SHA.fullmatch(head["sha"]))
    )


def threads(number, head):
    result = subprocess.run(
        ["gh", "api", "graphql", "-f", f"query={THREADS}", "-F", f"number={number}"],
        check=True, capture_output=True, text=True, timeout=45,
    )
    response = json.loads(result.stdout)
    if response.get("errors"):
        raise RuntimeError("Unable to verify review threads")
    pr = response["data"]["repository"]["pullRequest"]
    if pr["headRefOid"] != head or pr["reviewThreads"]["pageInfo"]["hasNextPage"]:
        return None
    return pr


def latest_verdicts(reviews, author):
    verdicts = {}
    for review in sorted(reviews, key=lambda row: row["id"]):
        reviewer = review.get("user")
        if not reviewer or reviewer["login"] == author:
            continue
        if review["state"] in {"APPROVED", "CHANGES_REQUESTED", "DISMISSED"}:
            verdicts[reviewer["login"]] = review
    return verdicts


def approval(pr, reviews, can_review):
    approved = False
    for login, review in latest_verdicts(reviews, pr["user"]["login"]).items():
        state = review["state"]
        if state == "DISMISSED" or not can_review(login, review):
            continue
        if state == "CHANGES_REQUESTED":
            return False
        if review["user"].get("id") == APPROVER_ID and review["commit_id"] == pr["head"]["sha"]:
            approved = True
    return approved


def approved_reviewer(login, review):
    if review["user"]["type"] != "User":
        return False
    if review["author_association"] not in {"OWNER", "MEMBER", "COLLABORATOR"}:
        return False
    result = api(f"repos/{REPO}/collaborators/{login}/permission")
    return result["permission"] in {"write", "maintain", "admin"}


def base_head():
    return api(f"repos/{REPO}/git/ref/heads/{BASE}")["object"]["sha"]


def branch_gate():
    rules = api(f"repos/{REPO}/rules/branches/{BASE}")
    return any(
        rule["type"] == "pull_request"
        and (params := rule["parameters"])["required_approving_review_count"] >= 1
        and params["dismiss_stale_reviews_on_push"]
        and params["required_review_thread_resolution"]
        and params["require_last_push_approval"]
        for rule in rules
    ) and any(
        rule["type"] == "required_status_checks"
        and (params := rule["parameters"])["strict_required_status_checks_policy"]
        and any(check["context"] == REQUIRED_CHECK for check in params["required_status_checks"])
        for rule in rules
    )


def passed_ci(run, sha, event):
    return (
        run["path"] == CI and run["event"] == event
        and (run.get("head_repository") or {}).get("full_name") == REPO
        and run["head_sha"] == sha
        and run["status"] == "completed" and run["conclusion"] == "success"
    )


def current_pr_ci(pr):
    sha = pr["head"]["sha"]
    query = urlencode({"event": "pull_request", "head_sha": sha, "per_page": 30})
    runs = api(f"repos/{REPO}/actions/workflows/{CI_FILE}/runs?{query}")["workflow_runs"]
    # GitHub can return an empty pull_requests array for pull_request runs.
    # The trusted CI workflow records the triggering head and base in its run name.
    run_name = f"Guiced agent CI PR #{pr['number']} head {sha} base {pr['base']['sha']}"
    matching = [run for run in runs if run["display_title"] == run_name]
    if not matching:
        return False
    latest = max(matching, key=lambda run: run["id"])
    if not passed_ci(latest, sha, "pull_request"):
        return False
    # Also honor checks and commit statuses that have actually been posted for this head.
    checks = api(f"repos/{REPO}/commits/{sha}/check-runs?filter=latest&per_page=100")
    if len(checks["check_runs"]) != checks["total_count"]:
        return False
    statuses = api(f"repos/{REPO}/commits/{sha}/status")
    return all(
        check["status"] == "completed" and check["conclusion"] in {"success", "neutral", "skipped"}
        for check in checks["check_runs"]
    ) and (statuses["total_count"] == 0 or statuses["state"] == "success")


def request_review(pr, token, app_slug):
    number, head = pr["number"], pr["head"]["sha"]
    marker = f"<!-- guiced-codex-review:{head} -->"
    path = f"repos/{REPO}/issues/{number}/comments"
    comments = api(path + "?per_page=100", pages=True)
    if any(marker in comment["body"] and comment["user"]["login"] == f"{app_slug}[bot]"
           for comment in comments):
        return
    api(path, token=token, method="POST", body={"body": (
        "@codex review\n\nPlease review this revision and report any blocking findings. "
        "If it is ready to merge, please recommend approval for the maintainer.\n\n"
        + marker
    )})
    print(f"Requested Codex review for PR #{number}")


def reconcile(token, app_slug):
    if not branch_gate():
        raise SystemExit("The required GitHub approval and CI rules are missing from master.")
    for candidate in api(f"repos/{REPO}/pulls?state=open&base={BASE}&per_page=100", pages=True):
        if not eligible(candidate, app_slug):
            continue
        number = candidate["number"]
        path = f"repos/{REPO}/pulls/{number}"
        pr = api(path)
        if not eligible(pr, app_slug):
            continue
        head = pr["head"]["sha"]
        review = threads(number, head)
        if review is None or any(not row["isResolved"] for row in review["reviewThreads"]["nodes"]):
            print(f"PR #{number} is waiting for review threads to be resolved.")
            continue
        request_review(pr, token, app_slug)
        if review["reviewDecision"] != "APPROVED" or not pr["mergeable"]:
            print(f"PR #{number} is waiting for GitHub approval or mergeability.")
            continue
        if not current_pr_ci(pr):
            print(f"PR #{number} is waiting for green CI on its current head and base.")
            continue
        reviews = api(path + "/reviews?per_page=100", pages=True)
        if not approval(pr, reviews, approved_reviewer):
            print(f"PR #{number} is waiting for GedMarc's approval on {head}.")
            continue
        latest = api(path)
        if (not eligible(latest, app_slug) or latest["mergeable_state"] != "clean"
                or latest["head"]["sha"] != head or latest["base"]["sha"] != pr["base"]["sha"]
                or latest["base"]["sha"] != base_head()):
            continue
        result = api(path + "/merge", token=token, method="PUT",
                     body={"sha": head, "merge_method": "merge"})
        if not result["merged"]:
            raise RuntimeError(f"GitHub did not merge PR #{number}")
        print(f"Merged PR #{number} at {head}")


def handoff(run_id):
    if not run_id.isdecimal():
        raise ValueError("Invalid Guiced agent CI run ID")
    run = api(f"repos/{REPO}/actions/runs/{run_id}")
    head = base_head()
    if run["head_branch"] != BASE or not passed_ci(run, head, "push"):
        return
    api(f"repos/{REPO}/actions/workflows/agent-pickup.yml/dispatches",
        method="POST", body={"ref": BASE})
    print("Dispatched Ready issue selection after passing Guiced agent CI on master")


def pickup_allowed(app_slug):
    if not branch_gate():
        raise SystemExit("The required GitHub approval and CI rules are missing from master.")
    head = base_head()
    runs_path = f"repos/{REPO}/actions/workflows/{CI_FILE}/runs"
    # GitHub's filtered runs index can lag the workflow_run completion event.
    recent_runs = api(f"{runs_path}?per_page=30")["workflow_runs"]
    runs = [
        run for run in recent_runs
        if run["event"] == "push" and run["head_branch"] == BASE and run["head_sha"] == head
    ]
    if not runs:
        query = urlencode({"event": "push", "branch": BASE, "head_sha": head, "per_page": 1})
        runs = api(f"{runs_path}?{query}")["workflow_runs"]
    latest = max(runs, key=lambda run: run["id"], default=None)
    if not latest or latest["head_branch"] != BASE or not passed_ci(latest, head, "push"):
        print(f"Waiting for passing Guiced agent CI on {BASE} at {head}.")
        return False
    for pr in api(f"repos/{REPO}/pulls?state=open&base={BASE}&per_page=100", pages=True):
        if eligible(pr, app_slug):
            print(f"Waiting for agent PR #{pr['number']} to merge.")
            return False
    return True


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["reconcile"]:
            reconcile(os.environ["PR_APP_TOKEN"], os.environ["APP_SLUG"])
        elif len(sys.argv) == 3 and sys.argv[1] == "handoff":
            handoff(sys.argv[2])
        elif sys.argv[1:] == ["pickup-gate"]:
            allowed = pickup_allowed(os.environ["APP_SLUG"])
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
                output.write(f"ready={str(allowed).lower()}\n")
        else:
            raise ValueError("Expected reconcile, handoff or pickup-gate")
    except subprocess.CalledProcessError:
        raise SystemExit("GitHub API request failed; review or merge eligibility could not be verified")

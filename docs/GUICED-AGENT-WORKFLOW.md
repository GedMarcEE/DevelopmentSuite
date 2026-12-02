# GuicedEE agent workflow

DevelopmentSuite pilots the NE1.World pickup, isolated issue worker, and PR lifecycle on `master`. It reads the Guiced MicroProfile TCK (#7), Native Image and Examples (#8), and Guiced Browser WebAssembly (#9) projects. The dispatcher and worker accept GuicedEE work from DevelopmentSuite issues created by `GedMarc`. Issues owned by child repositories need those repositories to be onboarded first, even when the issues appear on these projects.

## Issue pickup and review

- Define one outcome, the affected Guiced paths, acceptance checks, and required inputs in the issue. Link blockers using GitHub issue dependencies. Set the project status to **Ready**, then add `agent-ready` to authorize pickup. Add `kind: implementation` for work that must produce a PR.
- For a **Blocked** issue that should start as soon as its tracked prerequisites clear, add `agent-when-unblocked`. Use this for work whose blockers are recorded as GitHub dependencies or sub-issues. The next pickup can dispatch it once all those issues are closed. The worker rechecks the same conditions and applies `agent-started` when it claims the issue. A **No Action** card stays outside pickup.
- Pickup runs every 45 minutes and after green Guiced agent CI on the current `master` revision. It waits for existing agent PRs to merge. It selects up to two issues, including workers already queued or running, and verifies eligibility again before applying `agent-started`.
- The worker uses Java 25 and `./mvnw` for Maven checks against the [Guiced Maven endpoints](../GUICEDNET-PUBLISHING.md). Add `agent-native-toolchain` for issues that need the [pinned GraalVM](../tools/native-toolchain/README.md), which the workflow installs before the agent starts.
- PRs that change `tools/native-fixtures/` run the Docker fixture suite in GitHub Actions. The required workflow check waits for the fixture result. Native verification PRs can use the [executable verification workflow](../.github/workflows/native-verification.yml) to collect candidate evidence. The agent records local validation and names any expected hosted checks in its PR.
- The protected PR output permits GuicedEE paths, native verification tools, and documentation, including the specifically listed component POMs and READMEs. Registry writes use the existing publishing workflows. The PR links the issue with a closing keyword when the acceptance criteria are complete.
- The lifecycle asks Codex to review each revision with resolved threads and recommend approval when it is ready to merge. Submit **Approve** as `GedMarc` on the current head to trigger the merge workflow immediately. A second approval is optional. GitHub requires resolved conversations, approval after the last push, and a passing `Guiced agent workflow checks` check on an up-to-date branch. The merge job also checks the CI run's head and base plus the checks reported for the head commit. Changing the head or base can require a branch update, a new CI run, and fresh approval.
- A blocked worker reports its blocker in Actions. Review the result and remove `agent-started` to requeue intentionally. Completed evidence-only work can leave its result in the worker summary. GitHub closes a linked issue when an approved PR with a closing keyword merges.

## Model selection and cost

Mark a Markdown-only issue with `agent-docs-only` to pilot `gpt-6-luna`. The worker rechecks that label during admission and records the selected model in the run summary. Other issues use `gpt-6.2-sol`. If the work requires code, build, workflow, or configuration changes, remove the docs label before intentionally requeuing it.

`gpt-6.1-terra` checks the proposed patch before publication. Compare the worker and detection AIC in Actions against the initial Sol documentation runs, and review the resulting PRs before expanding the pilot. GitHub approval and merge checks use repository rules and CI evidence.

## Activation

The workflows use a GuicedEE-owned GitHub App installed on DevelopmentSuite. Give the App organization **Projects** read access and repository **Contents**, **Issues**, and **Pull requests** write access. Set the repository Actions variable `GUICED_AGENT_APP_ID` to the client ID, and configure `GUICED_AGENT_APP_PRIVATE_KEY` as a repository Actions secret. Enable Codex reviews on the repository for optional advisory reviews.

Supply `CODEX_API_KEY` through a GuicedEE organization Actions secret available to DevelopmentSuite or through a DevelopmentSuite repository Actions secret. If both secrets exist, GitHub uses the repository secret. See [GitHub's Actions secrets reference](https://docs.github.com/en/actions/reference/security/secrets).

Keep the GitHub ruleset active on `master` with stale approvals dismissed, an independent approval required after the last push, review threads resolved, and the `Guiced agent workflow checks` status required with strict up-to-date enforcement. Keep the agent App out of the bypass list. Both pickup and reconciliation verify the review and check rules before proceeding.

After the workflow files reach `master`, `GedMarc` can run **Dispatch ready Guiced issues** from the Actions tab to verify setup. Manual pickup, merge reconciliation, and reruns are restricted to `GedMarc`. GitHub Actions handles scheduled runs and the post-CI handoff. Disable that workflow to pause pickup and **Review and merge Guiced agent pull requests** to pause automated merging.

Regenerate the worker lock with `gh aw compile agent-issue-worker --strict` using gh-aw v1.2.2. Run the gate tests with `python3 -B -m unittest discover -s .github/ci -p 'test_agent_*.py'`.

# Agent Studio

Four tabs. Code: `frontend/src/features/agent-studio/`, `backend/app/agents.py`, `backend/app/workflows.py`.

| Tab | What it is | Real? |
|---|---|---|
| **Agents** | Every agent, its state, its one rule | Yes. From the backend |
| **Pipeline** | The checks of a product's latest assessment: order, on/off, conditions | Yes. Saved to the workflow engine |
| **Workflow Builder** | A canvas to draft agent graphs | Draft only. Saved in this browser; nothing runs it |
| **Live Execution** | Follows an assessment: checks, tool calls, findings, verdict | Yes. Real events (below). A labelled simulation only in development without a backend |

## Agents

`GET /agents`. State is `running` (working now, with what and on which product), `idle`, or `disabled` (planned, or needs an AI key).

**Built**

| Agent | Does | Rule |
|---|---|---|
| Testing Agent | Plain request to a checked test plan | Proposes only. You approve. Limits enforced |
| UI Journey Agent | Uses the app like a visitor | Every step checked. No form sent without approval |
| Failure Explainer | Explains a failed build | Advisory. Never changes a result |
| Orchestrator | Runs the checks in order | Fixed code. No AI |
| Policy Engine | PASS, FAIL or INCONCLUSIVE | Fixed rules. No AI |

**Planned, inspired by AWS.** Listed, never run. Each keeps the same rules.

| Agent | Pattern from | Does | Rule |
|---|---|---|---|
| Remediation | Amazon Q Developer | Finding to fix, as a diff | Diff only. The scanner must confirm the fix |
| Upgrade | Amazon Q Code Transformation | Moves old packages and runtimes forward | Builds and tests in the sandbox. Diff only |
| Developer | Amazon Q Developer | Issue to plan, diff and tests | Scratch copy. Never pushes |
| Reachability | Amazon Inspector | Is the vulnerable code actually used? | Adds a note. Never changes a severity |
| API Action | Bedrock Agents (action groups) | Chains calls from the API spec | Read-only. Approval to change data |
| Ops | DevOps Guru | Finds patterns in run logs and metrics | Reads only. Advisory |

What we take from AWS: agents work in a loop (reason, act through a fixed tool list, check the result), tools have fixed schemas, runs happen in an isolated sandbox with no internet, and what goes to the AI is redacted. What we don't copy: letting the AI change a severity or a verdict.

## Live Execution

`GET /assessments/{id}/events` (Server-Sent Events). Built from stored runs, results and the report, polled once a second. Only changes are sent; the stream ends when the assessment is finished and its report is built, or after an hour.

| Studio shows | From |
|---|---|
| A node per check, then **Verdict** | The assessment's workflow (checks turned off are left out) |
| Node state | The run, judged by the same fixed rules as the verdict: completed, failed, inconclusive, cancelled (skipped, with the reason) |
| Tool call | A run: tool name, success or failure |
| Finding | Each failed result, with its severity |
| Status, verdict | The assessment and its report |

Open from **Pipeline → Live**. Viewers can watch.

## Pipeline

The workflow of the latest assessment. Per check: **on/off**, **order**, **run if** an earlier check passed or did not pass. A check that needs approval (state-changing requests, form submits, heavy load) shows **Needs approval** and never starts by itself. Checks that already ran stay on. Skipped checks are listed in the report as not applicable, with the reason. Rules and API: [workflows.md](workflows.md).

## Verified

- 6 tests for the agent list, 23 for workflows, 9 for the event stream (including a real stream that ends on its own).
- 8 frontend tests: the editor's rules, and that the Studio accepts every event type the backend sends and builds the right picture from them.
- Not done: I haven't clicked through the tabs in a browser.

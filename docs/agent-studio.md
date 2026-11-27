# Agent Studio

Three tabs. Code: `frontend/src/features/agent-studio/`, `backend/app/agents.py`, `backend/app/workflows.py`.

| Tab | What it is | Real? |
|---|---|---|
| **Agents** | Every agent, its state, its one rule | Yes. From the backend |
| **Workflow** | The checks of a product's latest assessment, drawn as a flow: connect, order, on/off | Yes. Saved to the workflow engine |
| **Live** | Follows an assessment: checks, tool calls, findings, verdict | Yes. Real events (below). A labelled simulation only in development without a backend |

## Agents

### Registry

The **Agents** tab is the registry: every registered agent, built-in and custom (`GET /agents?scope=all`), in one table: name and ID, organization, role, development status, runtime status, provider and model, tools, enabled. Organization tabs, search, development and runtime status filters, all kept in the address (`?org=&q=&dev=&runtime=`). A row opens its configuration in a drawer (`?agent=`).

**Versions.** Every agent has configuration versions in `agent_versions`. Custom agents write one on each save (as before). Built-in agents now write one when their global configuration is saved, and the first time an assessment uses them. A version never changes. `GET /agents/{id}/versions`, `GET /agents/{id}/versions/{n}`; each has a `promptVersion` (a hash of the system prompt). The drawer's **Version History** shows them for every agent; rollback is for custom agents only. Code: `backend/app/agent_platform/versions.py`.

| Shown | Rule |
|---|---|
| Planned | `built` is false. Listed, nothing runs it |
| Disabled | Built, but the backend reports `disabled` (for example no AI key). The reason is shown |
| Available | Built and idle or running |
| Enabled | Planned agents have none; every other agent is enabled unless `disabled` |

Only what `GET /agents` returns is shown. Nothing is guessed. Code: `agents/registry.ts` (rules, 8 tests), `AgentsPanel.tsx`, `agents/AgentConfigView.tsx`.

### In an assessment (product page, Agents tab)

`GET /assessments/{id}/agents`: the whole registry, with what each agent did in this assessment. Statuses come only from the plan and the stored events:

| Status | Meaning |
|---|---|
| Selected | In the plan; the plan is waiting for approval |
| Waiting | In the plan; the run is going, the agent has not started |
| Running / Completed / Failed | From its `agent.started` / `agent.completed` / `agent.failed` events |
| Not run | In the plan, but the run ended before it started |
| Not selected | Enabled, not chosen by the Orchestrator for this request |
| Disabled | Turned off or planned |

Counts: registered, enabled, selected, executed. **View** opens a drawer with the exact configuration version the plan used (identity, system prompt, provider and model, tools, permissions, limits) and the agent's activity as a timeline. Editing is in Agent Studio, admins only; it makes a new version, so the one an assessment used stays as it was.

Why only two agents showed before: the tab listed only the plan's agents, inside a card of fixed height that cut the table off after about two rows.

### Runs (execution and monitoring)

The **Runs** tab starts an agent and shows every run. One engine: the same job queue and runtime as everything else.

**Start** (testers and admins; viewers see history only, and the backend refuses them): pick an **available** agent (planned and disabled ones are listed, not selectable), an optional product, and fill in the agent's input. The form is built from the agent's own input schema (`GET /agents/{id}`) and checked by the backend again; its messages show next to the field. **Start** is off while sending, and every attempt carries an `Idempotency-Key`, so a double click or a retry is the same run, never two.

**Lifecycle**

| State | Meaning |
|---|---|
| Queued | Waiting for a worker |
| Running | A worker has it (`started_at` set) |
| Completed / Failed | The agent finished (it may only report these two) |
| Cancelled | Cancelled while queued or running |
| Timed out | Longer than `AGNOGUARD_AGENT_RUN_TIMEOUT_S` (600 s) |

Every state change is one conditional update ("only if still in state X"), so a cancel can't be overwritten by a late completion, a timeout can't be overwritten by a finish, and a cancelled queued run is never started. A run still "running" after a restart is failed as **Interrupted** (never left stuck). Runs are database records and survive restarts.

**Monitor:** history (filter by agent and status, newest first, refreshes every 2 s while anything is active); a run's detail panel (address-linked `?run=`): state, created, started, finished, duration (live while running), product, model and tokens, **summary**, **output (advisory)**, **error** (code and message), input, and every **tool call** with status, duration, arguments and result. Output is shown as plain text.

**AI output is checked, never repaired.** The Testing Agent's reply must be exactly a plan: a summary, and items (each a real check: ui, api, performance, security or deployment, with a title and a reason; no more than asked for) or reasons for planning none. Anything else (not JSON, not an object, a missing or unknown field, an empty plan, too many items) **fails the run** as `AI_OUTPUT_INVALID`, with the problems by field and the model's original reply (secrets removed) kept in the output, and its token cost recorded. Nothing is guessed, filled in or replaced, so no invented plan can appear or be used. A markdown fence around valid JSON is accepted as formatting. Provider failures end as `MODEL_AUTH`, `MODEL_RATE_LIMIT`, `MODEL_CREDIT`, `MODEL_CONTEXT_LENGTH`, `MODEL_NOT_FOUND`, `MODEL_CONNECTION` or `MODEL_RESPONSE`; an error while setting a run up as `SETUP_ERROR`; a run left over by a restart as `INTERRUPTED`; one whose job ended or vanished as `ORPHANED` (fixed when the application starts).

**Rules:** an agent never decides a verdict or sets a run's state. Its output is advice; the Policy Engine's fixed rules still decide PASS, FAIL or INCONCLUSIVE. Secrets are removed from stored output, tool records and everything shown (common key patterns and the product's own saved secrets). An agent reads only inside its own product's source folder. At most `AGNOGUARD_AGENT_MAX_ACTIVE_RUNS` (5) runs wait or run at once (429 beyond). Start and cancel are audited (`agent.run.start`, `agent.run.cancel`).

**Not supported (yet):** only the Testing Agent has an implementation, so it is the only agent that can run; agents have no live token stream (the panel polls); nothing resumes an interrupted run; cancellation is cooperative (an agent stops at its next step, not mid-call); product access is the app's single shared workspace (roles decide who can start and cancel, there is no per-user product ownership). Code: `agent_platform/runtime.py`, `api/agents.py`, `runs/` (10 tests); backend `tests/test_agent_runs.py` (23).

### Configuration

Admins see a **Configuration** tab in an agent's details (built agents that use AI). Everyone else does not, and the backend refuses them anyway (`GET` and `PUT /agents/{id}/config` are admin-only: 401 signed out, 403 for tester and viewer).

| Field | Range | Applied when the agent runs |
|---|---|---|
| Enabled | on / off | Yes. A disabled agent can't be started (409) and shows as Disabled, "Turned off", in the registry |
| Provider | System default, Anthropic, OpenRouter | Yes |
| Model | text, up to 150; blank = default | Yes. Blank: the provider's or system model |
| Temperature | 0 to 2; blank = the agent's own | Yes |
| Max tokens | 256 to 8192 | Yes |
| Timeout | 10 to 900 s | Yes |

**Applies to:** all products, or one product. A product's own configuration wins; otherwise the global one; otherwise the defaults.

The form shows **Unsaved changes**, **Saved <time>** or **Defaults**. **Save** is on only when something changed and everything is valid; **Cancel** discards edits; **Defaults** fills the form with the defaults (press Save to keep them). The backend's own messages are shown for a refused value. Nothing is kept in the browser, and no key or secret is sent or shown.

**Gaps:** `parameters` is saved by the API but no agent reads it, so there is no field for it. There is no list of models, so Model is free text. There is no delete, so "Defaults" saves default values. Switching to another agent or closing the panel discards unsaved edits. Code: `agents/config.ts` (rules, 6 tests), `AgentConfigForm.tsx`; backend `agent_platform/config.py` (14 more in `tests/test_agent_config.py`).

`GET /agents`. State is `running` (working now, with what and on which product), `idle`, or `disabled` (planned, or needs an AI key).

**Built**

| Agent | Does | Rule |
|---|---|---|
| Testing Agent | Plain request to a checked test plan | Proposes only. You approve. Limits enforced |
| UI Journey Agent | Uses the app like a visitor | Every step checked. No form sent without approval |
| Failure Explainer | Explains a failed build | Advisory. Never changes a result |
| API Action Agent | Follows an id from a list to its item, from the API spec | GET only. Sends no data. Fixed code |
| Orchestrator | Runs the checks in order | Fixed code. No AI |
| Policy Engine | PASS, FAIL or INCONCLUSIVE | Fixed rules. No AI |

**Planned, inspired by AWS.** Listed, never run. Each keeps the same rules.

| Agent | Pattern from | Does | Rule |
|---|---|---|---|
| Remediation | Amazon Q Developer | Finding to fix, as a diff | Diff only. The scanner must confirm the fix |
| Upgrade | Amazon Q Code Transformation | Moves old packages and runtimes forward | Builds and tests in the sandbox. Diff only |
| Developer | Amazon Q Developer | Issue to plan, diff and tests | Scratch copy. Never pushes |
| Reachability | Amazon Inspector | Is the vulnerable code actually used? | Adds a note. Never changes a severity |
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

Open from **Workflow → Live**. Viewers can watch.

## Workflow

The workflow of the latest assessment, drawn like n8n. It is the real workflow, not a picture: Save writes it to the engine ([workflows.md](workflows.md)).

| On the canvas | Means |
|---|---|
| **Start** | Where the assessment begins |
| A check node (API, UI, Performance, Security, Deployment) | One step. Shows Ready, Running, Done, Failed, Waiting, Approval or Off |
| **Green dot** on a node | Connect it to a step that should run **if this one passed** |
| **Red dot** on a node | Connect it to a step that should run **if this one did not pass** |
| Line from Start | Always runs |
| **Verdict** | The fixed-rule result. Every step that nothing follows leads here (dashed) |

Order comes from the connections: a step is always placed after the one it follows, so a loop is impossible and refused. Delete a coloured line (select it, Backspace) to make that step Always. Select a step for On/Off and its condition as a list. Layout buttons fill the canvas: Standard, Quick, Security first, Stop early. Checks run one at a time, in this order. A step that needs approval stays Ready until you run it. Checks that already ran stay on. Old links with `mode=pipeline` or `mode=builder` open this tab.
## Verified

- 6 tests for the agent list, 23 for workflows, 9 for the event stream (including a real stream that ends on its own).
- 8 frontend tests: the editor's rules, and that the Studio accepts every event type the backend sends and builds the right picture from them.
- Not done: I haven't clicked through the tabs in a browser.




# AI agents: what to add and in what order

AgnoGuard already uses AI in two places, both advisory: [failure explanations](ai-explanations.md) and [UI journeys](ui-testing.md#part-2-ai-journeys). This page lists the agents worth adding across the whole lifecycle (not only security testing), the order to build them, and the rules that make an agent safe to run in production.

## Rules every agent follows

These come from how AgnoGuard already works ([security-model.md](security-model.md)). An agent that can't follow them isn't shipped.

| Rule | Why |
|---|---|
| **The repo is hostile input.** Code, comments, READMEs and scanner output can contain instructions aimed at the agent (prompt injection) | A scanned repo is written by someone we don't trust |
| **Agents suggest; fixed rules decide.** The PASS/FAIL verdict stays policy code (`policy.py`, [reports.md](reports.md)). An agent never changes a status or a severity of record | Keeps results explainable and auditable |
| **Structured output only.** The model returns JSON that is validated against a schema (Pydantic) before anything uses it. Invalid output is dropped, never repaired by guessing | No free text reaches a decision or a command |
| **Tool allowlist, least privilege.** Each agent gets only the tools it needs. No shell, no network, no credentials unless the job requires it and a human approved | A tricked agent can't do much |
| **Human approval for anything that changes something:** a pull request, a ticket, a state-changing request, a rotated key | Same approval rule as state-changing tests |
| **Redact before sending.** Secrets, tokens and customer data never go to the model (reuse `redact()`) | Keeps the AI provider out of the data |
| **Budgets and timeouts.** Token, step and time caps per run, with a hard stop | Cost and runaway loops |
| **Evals before release.** A fixed test set (planted vulnerabilities, known false positives, injection attempts) with a pass threshold, re-run on every prompt or model change | The only way to know an agent got better or worse |
| **Trace everything.** Prompt, tool calls, output, cost, model version, stored per run and linked to the audit log | Debugging and accountability |
| **Always say what it couldn't do.** "Not analysed" is shown, never a silent pass | Same as the "nothing passes by default" rule |

## The agents

Priority: **1** = build next, **2** = after the 13 phases, **3** = when running as a server product.

### Security

| # | Agent | What it does | Tools it gets | Guardrails | Priority |
|---|---|---|---|---|---|
| S1 | **Finding triage** | Groups duplicates, explains each finding in plain words, checks if the vulnerable code is actually reachable, flags likely false positives with a reason, orders by real risk | Read-only access to the source and the scan report | Advisory label next to the tool's severity; the owner can accept or dismiss; dismissals are logged | **1** |
| S2 | **Fix proposer** | Writes a fix: a dependency bump, a secret moved to an environment variable, a safer API call. Re-runs the scanner and the tests in a sandbox to prove the fix works | Source (write to a scratch copy), the sandbox, the scanners | Output is a diff or a pull request, never a push; needs approval; the scanner must confirm the finding is gone | 2 |
| S3 | **Exploit verifier** | Tries to prove a finding is real against the sandbox copy only (for example, shows the SQL injection returns data) | Sandbox network only, a request tool with an allowlist | Sandbox only, never a live URL; rate and time caps; every request logged; evidence stored | 2 |
| S4 | **Threat model** | From the code and discovery, draws data flows and lists threats (STRIDE), then suggests which scans matter most | Read-only source | Advisory; shown as a document, not as findings | 2 |
| S5 | **Secrets responder** | When a secret is found: says what it grants, where else it's used, and gives the rotation steps for that provider | Read-only source | Never calls the provider with the secret to "test" it | 2 |
| S6 | **Supply-chain reviewer** | Looks past known CVEs: abandoned or typo-squatted packages, risky install scripts, licence problems. Produces an SBOM | Package manifests, registry metadata | Advisory | 2 |
| S7 | **LLM-app red team** | For products that use LLMs: prompt injection, data leakage and jailbreak tests, using existing tools (promptfoo, garak, PyRIT) driven by an agent | Sandbox app URL only | Sandbox only; test prompts logged | 3 |

### Testing and quality

| # | Agent | What it does | Priority |
|---|---|---|---|
| T1 | **Testing Agent** (Phase 10) | Built: [testing-agent.md](testing-agent.md). Turns a plain-language request into a validated plan of checks; a fixed validator limits what any plan can do. Not yet tried with a live model | Done (v1) |
| T2 | **UI journey agent** (built) | Uses the app like a visitor, one checked step at a time | Done |
| T3 | **Flaky and regression analyst** | Compares runs of the same product, separates real regressions from noise (random API inputs, load variance) and explains the change | 2 |
| T4 | **Test writer** | Turns journeys and API findings into repeatable test files the team can keep in their own repo | 2 |

### Delivery and operations

| # | Agent | What it does | Priority |
|---|---|---|---|
| D1 | **Report writer** | Adds a plain-language summary on top of the fixed report ([reports.md](reports.md)), from the structured results and the policy verdict. It can't change either; every sentence links to a result | **1** |
| D2 | **Deployment reviewer** (Phase 9) | Reviews the Dockerfile, Kubernetes and Terraform files, health checks, config and rollback plan, and lists what's missing for production | 2 |
| D3 | **Compliance mapper** | Maps findings and evidence to OWASP ASVS, SOC 2 or ISO 27001 controls and shows the gaps | 2 |
| D4 | **Alert triage** | For a deployed product: reads alerts and logs, groups them, finds the likely cause, suggests the runbook step | 3 |
| D5 | **Incident assistant** | During an incident: timeline, status update drafts, postmortem draft | 3 |
| D6 | **Orchestrator helper** | The fixed orchestrator runs the checks in order today (Phase 11). An agent could suggest retries and what to do when one is blocked, within fixed policy | 2 |

### For AgnoGuard itself

| # | Agent | What it does | Priority |
|---|---|---|---|
| A1 | **Support helper** | Answers "why did my run stop?" from the run, the logs and these docs | 2 |
| A2 | **Docs keeper** | Opens a change to the docs when code changes (the rule in this repo: docs are updated with every change) | 2 |

## AWS-inspired agents

Listed in Agent Studio as planned: [agent-studio.md](agent-studio.md#agents). Build order: **Remediation** (S2 above), **Reachability**, **API Action**, **Upgrade**, **Developer**, **Ops**. Each keeps the rules above: it proposes, fixed code checks, a person approves anything that changes data.

## Build or adopt

| Need | Suggestion |
|---|---|
| Agent runtime | Pydantic AI (already planned for Phase 10) for typed, validated agents, or the Claude Agent SDK where an agent needs a loop with tools. Keep our own checked step loop for anything that touches a browser or a sandbox |
| Models | One shared client (`app/ai_client.py`). Use a small fast model for bulk work (triage of hundreds of findings) and the strongest model for fixes and verification. Keep the provider switchable |
| Code scanning | Keep Semgrep and add CodeQL if the repo is on GitHub. AI triage sits on top; it doesn't replace them |
| Autonomous pentest | Evaluate, don't build: products and open-source projects exist, but they need a sandbox and strict scope control. Start with S3 inside our own limits |
| Tracing and evals | OpenTelemetry for traces, plus an eval harness in `backend/tests` (planted-vulnerability projects, as the security tests already do) |

## Order

1. **S1 Finding triage.** Highest value and lowest risk: it only reads and explains. Builds on the existing AI client and the scan results.
2. **D1 Report writer**, on top of the fixed report and verdict (built in Phase 11). (T1, the Testing Agent, is built.)
3. **S2 Fix proposer**, after the "Update source" button and a repository write path exist.
4. **S3 Exploit verifier** and **D2 Deployment reviewer**.
5. The rest, as the product moves to a server ([production-readiness.md](production-readiness.md)).

## Ready for production means

An agent is production-ready when it has: a schema for its output, a tool allowlist, an approval step where it changes anything, budgets, an eval set with a pass threshold in CI, traces, and a documented "what it can't do". Built so far: T2 (UI journeys) and T1 (Testing Agent, v1).

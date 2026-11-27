# Gaps and limitations

Every known gap in AgnoGuard as of 2026-11-27, in one place: what is missing, what is weaker than it looks, and what has never been verified. It was checked against the code, not only the other docs.

Detail lives in the topic docs. This page links to them:
- [limitations.md](limitations.md): which projects can be tested, and what to do when one can't
- [production-readiness.md](production-readiness.md): how far AgnoGuard is from production
- [frontend-audit.md](frontend-audit.md): screen by screen

Severity: **High** means results or screens can mislead, or there is a safety risk. **Medium** limits what AgnoGuard can do. **Low** is polish.

## 1. Most important

| # | Gap | Severity | Where |
|---|---|---|---|
| 1 | **The QA Lead, Security Lead, DevOps Lead and Orchestrator Agent don't use their AI answer.** Each one calls the model, ignores the reply and returns a fixed result (`"needs-work"`, `"medium"`, `"healthy"`, empty findings) labelled "Phase 4 skeleton", with provider `placeholder`. A run shows **Completed** but holds no real analysis. | High | `backend/app/agent_platform/agents/*_lead.py`, `orchestrator_agent.py` |
| 2 | **Deployment operations are simulated.** Blue-green, canary and rolling create made-up container ids (`cnt_green_…`) and deploy nothing. System health uses fixed numbers (CPU 14.5 %, memory 28.2 %, disk 42 %). | High | `backend/app/deployments/strategies.py`, `monitoring.py`, `/deployments/*` |
| 3 | **The AI has not worked end to end with a live model.** The Testing Agent was only tested with a scripted model. The Ollama Cloud key returns HTTP 402 (no credit or plan), and the OpenRouter account had no credit earlier. | High | [testing-agent.md](testing-agent.md), [configuration.md](configuration.md) |
| 4 | **Email isn't built (Phase 12).** The owner email is stored but no report is sent. There are no invitations and no "forgot password". | Medium | [roadmap.md](roadmap.md) |
| 5 | **Only one machine.** The API, job queue, database, sandboxes and scanners all run on this PC. A restart stops running work. | Medium | [production-readiness.md](production-readiness.md#platform) |
| 6 | **Sandboxes share the host.** They use Docker on this PC. gVisor is supported in code but isn't installed or tested, and there is no microVM option. | Medium | [sandbox.md](sandbox.md) |

## 2. Features not built

| Feature | State |
|---|---|
| Email the report (Phase 12) | Not built. Email provider still undecided |
| Hardening, end-to-end tests (Phase 13) | Not started |
| Recurring runs, "Update source" (fetch the latest commit) | Not built. "Re-analyse" doesn't fetch new commits: you have to re-add the product |
| Fix as a diff (AI proposes a patch, the scanner confirms it) | Not built (roadmap P6) |
| Planned agents: Remediation, Upgrade, Developer, Reachability, Ops | Listed only, can't run |
| Threat modelling, red team, exploit validation, AI-app security | Missing ([ai-workforce-audit-and-plan.md](ai-workforce-audit-and-plan.md#3-missing-roles-summary)) |
| Mobile testing, mutation testing | Missing |
| Cloud, IaC, Kubernetes or Helm review and provisioning | Missing; only a local Docker sandbox exists |
| Real deployment to an environment | Simulated (see 1.2). Undecided whether "Deployment" means readiness only |
| Approval and Email steps in workflows; workflows shared between products | Not built ([workflows.md](workflows.md#not-yet)) |
| Screenshots inside the report; old report versions in the UI | Not built ([reports.md](reports.md#not-yet)) |
| Compose (multi-service) apps | Refused: "Compose apps aren't supported yet" |
| Logs to a file, free-disk warning, start with Windows | Still open in roadmap P1 |

## 3. AI and agents

- **Lead agents are skeletons** (see 1.1). Their input schemas, configuration, versioning and run tracking are real. The output is not.
- **Agents have one tool.** Only `FilesystemTool` is registered. The 13 tools in the Agent Command Center are the check adapters, not tools an agent can call.
- **Project memory (RAG) isn't connected.** `memory/project_memory.py` and its table exist, but no API or agent uses them. Without an embedding key, embeddings come from a hash-based stand-in, not a real model.
- **Without an AI key**, model calls are marked `simulated`. UI journeys are skipped, planning is refused, and the explainer says it needs a key.
- **Output quality depends on the model.** Plans and journeys must be read before they're approved. The verdict never uses AI (fixed rules), but plans and journeys do.
- **Ollama is subscription-billed**, so its cost isn't estimated. Per-token costs are only as accurate as the provider's reported usage.
- **Agent runs:** 600 s limit, 5 active at a time. A plan whose check is interrupted by a restart stays "running" until stopped.

## 4. What can be tested

Full list with fixes: [limitations.md](limitations.md). In short:

- **Stacks built automatically:** Node, Python (FastAPI, Flask, Django, Streamlit), plain PHP and static sites. Go, Java, .NET, Ruby and Laravel need a Dockerfile or a Live URL.
- **Versions:** Python 3.8–3.13 and Node 12–22. Python 2 is refused.
- **Databases:** only PostgreSQL, MySQL, MongoDB and Redis start next to the app. Queues, search engines and other services don't. Credentials AgnoGuard can't parse fall back to defaults. Django fixtures aren't loaded.
- **No internet while the app runs** (by design). Payment, email and AI features fail inside the sandbox.
- **Logins:** header tokens only. Cookie and form logins aren't supported, including in AI journeys.
- **Code sources:** private repos need a GitHub token. Without it you get 60 downloads an hour. Submodules and LFS files are missing from GitHub downloads. Private package registries aren't supported.
- **Size and time limits:** 200 MB upload, 15-minute build, 1 GB memory and 1 CPU, 30-minute app lifetime.
- **Not testable:** desktop apps, mobile apps, CLIs and libraries (only the security scan applies). gRPC, WebSockets, background workers and scheduled jobs aren't tested.

## 5. What a result proves

| Check | Limits |
|---|---|
| API | Needs an OpenAPI spec (most Flask, PHP and Express apps have none). Inputs are random, so two runs can differ. Writes only with approval. Linked calls use GET only |
| Performance | GET only. Path ids are filled with `1`. Numbers come from 1 CPU, so they're good for comparing runs, not as production figures |
| UI | Up to 50 pages, depth 5. Forms are sent only with approval. No visual regression, accessibility or cross-browser checks |
| Security | Pattern-based (Semgrep, Gitleaks, OSV-Scanner, Trivy). ZAP is passive and unauthenticated. No reachability analysis: every high finding is assumed real. No taint tracking, no BOLA/IDOR tests, no AI triage or fixes. Packages guessed from imports aren't scanned |
| Deployment | Readiness only. Restart, graceful shutdown, memory and startup budgets, migrations and rollback aren't tested |
| Verdict | **PASS means no problem was found** within the inputs and time tried. It doesn't prove the app is correct or secure. Blocked, skipped and errored checks are never a pass |

## 6. Security of AgnoGuard itself

| Gap | Risk |
|---|---|
| Email and password only. **SSO and two-factor aren't wired in.** `iam/oidc.py` exists, but nothing uses it, and it signs tokens with a shared HMAC secret (default `test-secret-key-…`) rather than the identity provider's keys | Not ready for companies. Don't enable the module as it stands |
| One shared workspace, no per-product access | Every user sees every product, run and finding |
| Sign-in attempt limits are kept in memory | Reset on every backend restart |
| HTTP on 127.0.0.1 only. No HTTPS, reverse proxy or rate limits on the API | Fine for one PC, unsafe on a network |
| The sandbox port can be reached by any program on this PC | Fine on a personal PC, not on a shared server |
| Scanners reach the internet freely by default. The egress allowlist proxy exists but is off (`AGNOGUARD_SCANNER_EGRESS_PROXY=false`) until it's proven on this machine's Docker | Package names and versions leave the machine |
| The build step has internet access (pip, npm) | A malicious install script can reach out while the image builds |
| No external security review or penetration test | Required before handling customer code |

What already protects you: [security-model.md](security-model.md).

## 7. Platform and operations

| Gap | Effect |
|---|---|
| The job queue runs inside the API process (2 threads) | A restart stops work (it's re-queued and its sandboxes are stopped). No scaling |
| PostgreSQL runs in Docker on this PC | Docker Desktop must be running. Backups (daily, 7 kept) are on the same D: disk |
| Without PostgreSQL, workflow checkpoints are held in memory | On SQLite, a restart loses paused workflows |
| Evidence and workspaces stay on local disk, deleted only with their product | Disk use grows with every run. C: is nearly full |
| The S3/MinIO evidence storage is only an interface (`storage/base.py`) | No object storage and no retention rules |
| Monitoring: Prometheus `/metrics` and OpenTelemetry/Langfuse tracing exist | No dashboards, no alerts and no restore drill |
| The UI polls every 1.5–2 s; only Live Execution streams | Wasteful with many open pages |
| Windows-only start scripts and paths | Not tried on Linux. No container images for AgnoGuard |
| Git and CI are set up but **not pushed to GitHub**, and `git` isn't on PATH in PowerShell | CI has never run. No shared history or review |
| Some settings are read from `.env` only | Changes need a file edit and a restart |

## 8. Code that exists but isn't connected

This code can make the project look further along than it is. Each piece needs to be wired in properly or removed.

| Module | State |
|---|---|
| `iam/oidc.py` | Not imported anywhere outside `iam/` |
| `storage/base.py` | Abstract only. No S3 implementation and no callers |
| `memory/` (project memory, embeddings) | Only its table is used |
| `deployments/` strategies and rollback | Reachable through `/deployments/*`, but simulated (1.2) |
| `agent_platform/agents/*_lead.py`, `orchestrator_agent.py` | Return fixed output (1.1) |
| `frontend/src/data/sample.ts`, `live/simulation.ts` | Development-only sample data, switched off |

## 9. Frontend

Full audit: [frontend-audit.md](frontend-audit.md). Still open:
- No menu button on phones. Below 1024 px the sidebar collapses to icons and tables scroll sideways.
- When a session ends (401), unsaved drafts such as a workflow being edited are lost.
- The Agent Studio "reading 'map'" crash was reported but never reproduced.
- No linter, only 7 frontend test files (logic only), and no page, form or browser tests.
- **Settings** is mostly read-only: most values are changed in `backend/.env`.

## 10. How AgnoGuard itself is tested

- 54 backend test files. Many run real Docker, Schemathesis, Locust, browser, scanner and PDF tools, so the full suite is slow and needs Docker.
- No end-to-end test through the browser of the whole flow (add product → report). There is only a manual checklist ([manual-test-checklist.md](manual-test-checklist.md)).
- No load test of AgnoGuard itself.
- CI has never run (not pushed).

## 11. Never verified

| Item | Why |
|---|---|
| Testing Agent, lead agents and custom agents with a live model | No AI account with credit |
| Ollama Cloud end to end | The key returns 402 |
| gVisor runtime | Not installed on this PC |
| Scanner egress proxy | Off by default, not proven on this Docker |
| Linux deployment | Never tried |
| Dark mode and mobile layouts across all screens | Only the agent screens were checked in a real browser |
| The latest explainer and provider tests (2026-11-27) | That test run was interrupted before it started |

## 12. Suggested order

1. **Stop misleading results.** Make the lead agents parse and validate the model's reply, the way the Testing Agent does, or mark them *Planned*. Label the deployment endpoints *Simulation* or hide them.
2. **Get a working AI account** and run the Testing Agent and the lead agents once for real.
3. **Push to a private GitHub repo** so CI runs.
4. **Finish P1:** logs to a file, a free-disk warning, a disk clean-up policy, start with Windows.
5. **Email (Phase 12)**, after choosing a provider.
6. **"Update source" and recurring runs (P5)**, then **fix as a diff (P6)**.
7. **Compose apps and cookie/form logins**, which unblock the most projects.
8. **Before any server or team use:** a separate worker, HTTPS, SSO or two-factor done properly (replace the HMAC stub), per-product access, isolated sandbox hosts, object storage, alerts, and a security review.

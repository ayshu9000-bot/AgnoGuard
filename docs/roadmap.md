# Roadmap

Each phase ends with a real run; nothing is marked done from mocks. The shared planning doc with the full detail per phase: https://claude.ai/artifact/CtJn8mm5xGxyJdC77muJDz

| # | Phase | Status | Doc |
|---|---|---|---|
| 1 | Inspection | Done | – |
| 2 | Product intake + discovery | Done | [product-intake.md](product-intake.md) |
| 3 | API testing (Schemathesis) | Done | [api-testing.md](api-testing.md) |
| 4 | New flow: type + owner email + assessments | Done | [assessments.md](assessments.md), [workflow.md](workflow.md) |
| 5 | Sandbox (Docker) | Done | [sandbox.md](sandbox.md) |
| 6 | Performance testing (Locust) | Done | [performance-testing.md](performance-testing.md) |
| 7 | UI testing: page crawl + AI journeys (Playwright, OpenRouter) | Done | [ui-testing.md](ui-testing.md) |
| 8 | Security checks (Semgrep, Gitleaks, OSV-Scanner, Trivy, ZAP baseline) | Done | [security-testing.md](security-testing.md) |
| 9 | Deployment readiness (build, start, health, Hadolint) | Done | [deployment-readiness.md](deployment-readiness.md) |
| 10 | Testing Agent: plain-language request to a validated plan | Done (v1, not yet tried with a live model) | [testing-agent.md](testing-agent.md) |
| 11 | Orchestrator, policy verdict, report (HTML + PDF) | Done | [reports.md](reports.md) |
| 12 | Email the report to the owner | Planned | – |
| 13 | Hardening, end-to-end tests, docs | Planned | – |

## Plan: production ready on this PC (set 2026-11-23)

Stay on this PC (no server, no cloud). Order matters: each step ends with a real run.

| # | Step | Why | Status |
|---|---|---|---|
| P1 | **Keep it running:** daily database backup (keep 7), a health check, logs to a file, free-disk warning, start with Windows | A PC app must survive restarts and a full disk. C: is at 3 GB | In progress |
| P2 | **Email the report** (Phase 12) | The flow isn't finished until the owner gets the report | Needs your email service choice |
| P3 | **Workflows:** define the pipeline as steps you can edit (see below), run by the orchestrator | The "n8n-like" part | Done: [workflows.md](workflows.md) |
| P4 | **Agent Studio on real data:** agent list, Pipeline editor, real Live Execution | Usable by non-developers | Done: [agent-studio.md](agent-studio.md). Still a draft tool: the canvas Workflow Builder (can't run). Next: make the canvas produce a real workflow |
| P5 | **Recurring runs + "Update source"** (fetch the latest commit; run weekly) | Production means continuous, not once | After P3 |
| P6 | **Fix as a diff** (AI proposes a patch you review; the scanner must confirm it's gone) | Turns findings into action | After P5 |
| P7 | **Final hardening:** end-to-end test, load test of AgnoGuard itself, security review, two-factor sign-in | Phase 13 | Last |

### Workflows (P3)

A workflow is an ordered list of **allowed steps**, stored as data, validated by the backend, run one at a time by the orchestrator. Today's fixed order becomes the default workflow.

| Step type | Does |
|---|---|
| Source | Fetch and analyse |
| Build | Start the sandbox |
| Check | UI, API, Performance, Security or Deployment, with its limits |
| Approval | Waits for a person (needed before anything that changes data) |
| If | Run the next step only when a check passed or failed |
| Report | Verdict and report |
| Email | Send the report |

Rules that don't change: only these step types (no shell, no custom code); limits and approvals stay enforced by the backend; the verdict is still fixed rules; blocked or errored is never PASS. The AI may suggest a workflow (as the Testing Agent does for plans); it never runs one by itself.

## After the 13 phases: AI agents

See [ai-agents.md](ai-agents.md) for the agents worth adding and the order.

## Open decisions

- Email provider for Phase 12 (Gmail app password, Outlook, or a service such as SendGrid).
- Saved default owner email in Settings, or typed each time (today: typed each time).
- "Deployment" = readiness check only (current plan), or real deployment too.
- Where to host the Git repository (a private GitHub repo makes the CI workflow run). On hold.
- ~~Hosting~~: decided 2026-11-23, stay on this PC with PostgreSQL ([database.md](database.md)).

## Known follow-ups

- Compose-based apps (several services).

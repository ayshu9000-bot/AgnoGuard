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

## After the 13 phases: AI agents

See [ai-agents.md](ai-agents.md) for the agents worth adding and the order.

## Open decisions

- Email provider for Phase 12 (Gmail app password, Outlook, or a service such as SendGrid).
- Saved default owner email in Settings, or typed each time (today: typed each time).
- "Deployment" = readiness check only (current plan), or real deployment too.
- Where to host the Git repository (a private GitHub repo makes the CI workflow run).

## Known follow-ups

- Block internet access from running sandboxes (needs test tools inside the sandbox network).
- Compose-based apps (several services).
- Database migrations (today: new tables are created automatically; new columns need a fresh database).

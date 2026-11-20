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
| 7 | UI testing: 7a page crawl (Playwright), 7b AI journeys (Browser Use) | 7a built, live run pending · 7b next | [ui-testing.md](ui-testing.md) |
| 8 | Security checks (Semgrep, Gitleaks, OSV-Scanner, Trivy, ZAP baseline) | Planned | – |
| 9 | Deployment readiness (build, start, health, Hadolint) | Planned | – |
| 10 | Testing Agent (Pydantic AI planner) | Planned | – |
| 11 | Orchestrator, policy verdict, report | Planned | – |
| 12 | Email the report to the owner | Planned | – |
| 13 | Hardening, end-to-end tests, docs | Planned | – |

## Open decisions

- Email provider for Phase 12 (Gmail app password, Outlook, or a service such as SendGrid).
- Saved default owner email in Settings, or typed each time (today: typed each time).
- "Deployment" = readiness check only (current plan), or real deployment too.
- Where to host the Git repository (a private GitHub repo makes the CI workflow run).

## Known follow-ups

- Block internet access from running sandboxes (needs test tools inside the sandbox network).
- Compose-based apps (several services).
- Database migrations (today: new tables are created automatically; new columns need a fresh database).

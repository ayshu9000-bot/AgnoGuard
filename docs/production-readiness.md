# Production readiness

Status on 2026-11-23. Updated whenever a gap is closed.

## Summary

| Use | Readiness |
|---|---|
| Internal tool, one person, one Windows machine | **Usable now** for API and performance checks on Node, Python, PHP and static apps |
| Team tool on a shared server | **Not planned for now** (decision 2026-11-23: stay on this PC). Sign-in, roles and PostgreSQL are done; a server would still need HTTPS and monitoring |
| Product sold to customers | **Far.** Needs everything above, plus email, multi-tenant isolation and a security review |

Most planned features are built (phases 1–11 of 13). The parts that are built work end to end and are tested against real tools. What's missing is mostly **email** (Phase 12) and **platform** (deployment, operations).

## What is solid today

- Intake from GitHub and ZIP, with safe extraction and clear errors.
- Static discovery of languages, frameworks, start commands and API specs.
- A Docker sandbox with strict limits, auto-stop and cleanup, verified with `docker inspect`.
- API testing (Schemathesis), performance testing (Locust), UI testing (Playwright) and security scans (Semgrep, Gitleaks, OSV-Scanner, Trivy, optional ZAP), all with safe defaults, approvals and hard caps.
- Security scans read the source only and run in locked-down containers; reports are scrubbed so secrets don't reach the evidence.
- Checks start by themselves; every state has a plain next-step message.
- 221 backend tests, including real Docker, Schemathesis, Locust, browser, security scanner and PDF runs.
- Each assessment ends with a fixed-rule verdict and an HTML + PDF report with evidence hashes.
- Secrets are encrypted at rest and redacted from logs and evidence. There is an audit log.

## Limitations

### Features not built yet

| Missing | Impact | Phase |
|---|---|---|
| ~~Security checks~~ | Built (2026-11-22). Still missing: AI triage and fixes ([ai-agents.md](ai-agents.md)), SAST of compiled languages without rules, authenticated web scans | 8 |
| ~~Deployment readiness~~ | Built (2026-11-23, [deployment-readiness.md](deployment-readiness.md)). No restart, shutdown or load-resilience proof | 9 |
| ~~Testing Agent~~ | Built (2026-11-22, [testing-agent.md](testing-agent.md)). Needs a try with a live model; not wired into the automatic assessment | 10 |
| ~~Policy verdict + report~~ | Built (2026-11-23, [reports.md](reports.md)). Old versions not listed in the UI; no screenshots inside the report | 11 |
| Email to the owner | The owner email is stored but nothing is sent | 12 |

### Which apps can be tested

| Limitation | Effect |
|---|---|
| Only Node, Python (FastAPI, Flask, Django, Streamlit), plain PHP and static sites are built automatically | Go, Java, .NET, Ruby, Laravel need their own Dockerfile or a Live URL |
| No compose; only PostgreSQL, MySQL, MongoDB and Redis are started next to the app | Apps needing other services (queues, search, other apps) don't fully work |
| Database credentials AgnoGuard can't read fall back to defaults | Some apps can't connect; set them in App settings |
| Dependencies guessed from imports when there's no `requirements.txt` | A wrong guess means a failed build (shown in Logs) |
| API testing needs an OpenAPI spec | Flask/PHP sites without one only get performance tests |
| Performance tests send GET requests only | No load on forms, logins or checkout flows |
| Test login is header-only (token, API key) | Cookie/form logins aren't supported |
| Desktop apps and libraries | Nothing to run; only the security scan applies |
| Private repos and the 5000/hour limit need `AGNOGUARD_GITHUB_TOKEN` | Without a token: public repos only, 60 downloads per hour |
| "Re-analyse" doesn't fetch new commits | Re-add the product for the latest code |

### Platform

| Limitation | Risk |
|---|---|
| Email and password only; one shared workspace | No SSO or two-factor; everyone sees every product |
| API on 127.0.0.1 only, no HTTPS | Not reachable by a team; fine for local use |
| PostgreSQL runs in Docker on this PC | Needs Docker Desktop running. Daily backup, last 7 kept, on the same disk (D:): copy them elsewhere for a real disaster |
| Job queue runs inside the API process (2 threads) | Restarting the API stops running work (it's re-queued, sandboxes are stopped) |
| Product source and evidence on local disk, never cleaned up except on delete | Disk grows with every product and run |
| Semgrep, OSV-Scanner and Trivy containers need the internet (rules and databases) | Only package names and versions leave the machine, but egress is open |
| Sandbox port is reachable by any program on the same machine | Fine on a personal PC, not on a shared server |
| Polling every 1.5–2 s, no live push | Wasteful with many open pages |
| Prometheus `/metrics` and OpenTelemetry tracing exist; no dashboards or alerting | Failures are only noticed in the UI and logs. Full list: [gaps-and-limitations.md](gaps-and-limitations.md) |
| In Git with a CI workflow, but not pushed to GitHub yet | CI hasn't run on GitHub; no shared history or review |
| Windows-focused start scripts and paths | Linux server deployment not tried |
| Overview, Agent Studio and some menu items are partly placeholders ("Soon") | Unfinished screens are visible to users |

## Improvements, in order

### 1. Make what exists dependable (small to medium)

1. ~~Put the project in Git and add CI~~ (done 2026-11-19). Remaining: push to a private GitHub repo so CI runs.
2. ~~Per-product environment variables and secrets~~ (done 2026-11-20, with test login headers).
3. ~~Database services for the sandbox~~ (done 2026-11-20: PostgreSQL, MySQL, MongoDB, Redis; also language versions and compatibility mode).
4. Compose support for multi-service apps.
5. ~~GitHub token for private repos and a higher limit~~ (done: `AGNOGUARD_GITHUB_TOKEN`).
6. "Update source" button that fetches the latest commit.
7. ~~Block sandbox internet access after the build~~ (done 2026-11-23: internal network + relay, [sandbox.md](sandbox.md#no-internet)).
8. Disk clean-up policy for old evidence and workspaces.

### 2. Finish the product (large)

~~Phases 8–11~~ (done: security checks, deployment readiness, the Testing Agent, the policy verdict and report). Remaining: Phase 12, email. After it, the "Full assessment" promise is kept end to end.

### 3. Make it a server product (large)

1. ~~Login and roles~~ (done 2026-11-20: admin / tester / viewer, [users-and-roles.md](users-and-roles.md)). Remaining: SSO and two-factor for companies; organisations if it's ever sold to several customers.
2. ~~Postgres instead of SQLite, with Alembic migrations~~ (done 2026-11-23, on this PC in Docker: [database.md](database.md)). ~~Scheduled backups~~ (daily, 7 kept). The plan to production: [roadmap.md](roadmap.md#plan-production-ready-on-this-pc-set-2026-11-23).
3. A separate worker service and queue (e.g. Redis-based), so API restarts don't stop work and workers can scale.
4. Sandboxes on separate, disposable hosts or a Kubernetes cluster, never on the API server.
5. HTTPS, a reverse proxy, rate limits, request size limits.
6. Object storage for evidence (S3-compatible), with retention rules.
7. Server-sent events instead of polling.
8. Logging, metrics, alerts, backups and a restore drill.
9. Linux deployment (Docker images for the API, worker and web app).
10. External security review and penetration test before handling customer code.

## Production checklist

| Item | Done |
|---|---|
| Core flow works end to end | Yes, up to the report (email not built) |
| Automated tests | Yes (229 backend, all passing on SQLite and on PostgreSQL; 27 frontend) |
| Tools and base images pinned | Yes |
| Secrets encrypted and redacted | Yes |
| Audit log | Yes |
| Source control and CI | Partly (Git + CI workflow; not on GitHub yet) |
| Authentication and authorisation | Yes (email + password, admin/tester/viewer); no SSO or two-factor |
| Production database and migrations | Yes (PostgreSQL 16 in Docker on this PC, Alembic) |
| Separate workers | No |
| Isolated sandbox hosts, no egress | Partly (running apps have no internet; sandboxes still share this PC) |
| HTTPS and network hardening | No |
| Monitoring, alerting, backups | No |
| All planned checks, verdict, report, email | Partly (11 of 13 phases; email missing) |
| Security review | No |

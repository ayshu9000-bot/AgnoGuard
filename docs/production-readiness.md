# Production readiness

Status on 2026-11-19. Updated whenever a gap is closed.

## Summary

| Use | Readiness |
|---|---|
| Internal tool, one person, one Windows machine | **Usable now** for API and performance checks on Node, Python, PHP and static apps |
| Team tool on a shared server | **Not ready.** Sign-in and roles are done (2026-11-20). Still needs a real database, a server deployment with HTTPS, monitoring |
| Product sold to customers | **Far.** Needs everything above, plus the remaining checks, reports, email, multi-tenant isolation and a security review |

About half of the planned features are built (phases 1–6 of 13). The parts that are built work end to end and are tested against real tools. What's missing is mostly **breadth** (more checks, reports, email) and **platform** (users, deployment, operations).

## What is solid today

- Intake from GitHub and ZIP, with safe extraction and clear errors.
- Static discovery of languages, frameworks, start commands and API specs.
- A Docker sandbox with strict limits, auto-stop and cleanup, verified with `docker inspect`.
- API testing (Schemathesis) and performance testing (Locust), both with safe defaults, approvals and hard caps.
- Checks start by themselves; every state has a plain next-step message.
- 113 backend tests, including real Docker, Schemathesis and Locust runs.
- Secrets are encrypted at rest and redacted from logs and evidence. There is an audit log.

## Limitations

### Features not built yet

| Missing | Impact | Phase |
|---|---|---|
| AI-driven UI journeys (Browser Use) | The UI check opens pages and follows links, but doesn't log in, fill forms or walk flows like checkout | 7b |
| Security checks (Semgrep, Gitleaks, OSV-Scanner, Trivy, ZAP) | No vulnerability, secret or dependency findings | 8 |
| Deployment readiness | Only "does it build and start" is known, from the sandbox | 9 |
| Testing Agent (AI planner) | Checks use fixed defaults, not a plan tailored to the app | 10 |
| Policy verdict + report | No PASS/FAIL/INCONCLUSIVE, no report document | 11 |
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
| Desktop apps and libraries | Nothing to run; only security checks (Phase 8) will apply |
| Private repos and the 5000/hour limit need `AGNOGUARD_GITHUB_TOKEN` | Without a token: public repos only, 60 downloads per hour |
| "Re-analyse" doesn't fetch new commits | Re-add the product for the latest code |

### Platform

| Limitation | Risk |
|---|---|
| Email and password only; one shared workspace | No SSO or two-factor; everyone sees every product |
| API on 127.0.0.1 only, no HTTPS | Not reachable by a team; fine for local use |
| SQLite database | One machine only; no concurrent servers; manual backups |
| No database migrations | A new column on an existing table needs a fresh database |
| Job queue runs inside the API process (2 threads) | Restarting the API stops running work (it's re-queued, sandboxes are stopped) |
| Product source and evidence on local disk, never cleaned up except on delete | Disk grows with every product and run |
| Sandbox containers can reach the internet | A malicious app could call out while it runs |
| Sandbox port is reachable by any program on the same machine | Fine on a personal PC, not on a shared server |
| Polling every 1.5–2 s, no live push | Wasteful with many open pages |
| No monitoring, metrics or alerting | Failures are only visible in the UI and logs |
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
7. Block sandbox internet access after the build (internal network, test tools attached to it).
8. Disk clean-up policy for old evidence and workspaces.

### 2. Finish the product (large)

Phases 7–12: UI testing, security checks, deployment readiness, the Testing Agent, the policy verdict and report, and email. After these, the "Full assessment" promise is kept end to end.

### 3. Make it a server product (large)

1. ~~Login and roles~~ (done 2026-11-20: admin / tester / viewer, [users-and-roles.md](users-and-roles.md)). Remaining: SSO and two-factor for companies; organisations if it's ever sold to several customers.
2. Postgres instead of SQLite, with Alembic migrations.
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
| Core flow works end to end | Yes (testing checks) |
| Automated tests | Yes (113 backend, 27 frontend) |
| Tools and base images pinned | Yes |
| Secrets encrypted and redacted | Yes |
| Audit log | Yes |
| Source control and CI | Partly (Git + CI workflow; not on GitHub yet) |
| Authentication and authorisation | No |
| Production database and migrations | No |
| Separate workers | No |
| Isolated sandbox hosts, no egress | No |
| HTTPS and network hardening | No |
| Monitoring, alerting, backups | No |
| All planned checks, verdict, report, email | No (6 of 13 phases) |
| Security review | No |

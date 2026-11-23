# Architecture

AgnoGuard is two programs on one machine: a React web app and a FastAPI backend. The backend owns all state and does all work through a database-backed job queue. Product code only ever runs inside Docker containers.

```mermaid
flowchart LR
  UI["Web app<br/>React · Vite<br/>localhost:5173"] -- "/api/v1 (proxied)" --> API["Backend API<br/>FastAPI<br/>127.0.0.1:8000"]
  API --> DB[("PostgreSQL 16<br/>Docker · 127.0.0.1:5433")]
  API --> Q["Job runner<br/>(threads)"]
  Q --> Intake["Intake + discovery<br/>(read files only)"]
  Q --> Sandbox["Sandbox<br/>Docker CLI"]
  Q --> Tools["Test tools<br/>Schemathesis · Locust · Playwright · Security scanners"]
  Intake --> GH["GitHub API"]
  Sandbox --> Docker[("Docker Desktop<br/>containers")]
  Tools -- "HTTP to 127.0.0.1:port<br/>or authorised live URL" --> Docker
```

## Components

| Part | Where | Job |
|---|---|---|
| Web app | `frontend/` | Screens, forms, polling. No business logic, no secrets. Talks only to `/api/v1`. |
| API | `backend/app/api/` | REST endpoints. Validates input, checks ownership, writes the audit log, enqueues jobs. |
| Job runner | `backend/app/jobs.py` | Runs background work from the `jobs` table: claims one job at a time per worker (2 workers), survives restarts. |
| Intake | `backend/app/products/intake.py` | GitHub download and safe ZIP extraction. |
| Discovery | `backend/app/products/discovery.py` | Static analysis: languages, frameworks, start commands, API specs. Reads files only. |
| Assessments | `backend/app/assessments.py` | What the owner asked to check, and where each check stands (derived from real data on every read). |
| Sandbox | `backend/app/sandbox/` | Build recipe, Docker wrapper, lifecycle, auto-stop. |
| Testing | `backend/app/testing/` | Runs adapters (one per tool), stores normalised results and evidence. |
| Planner | `backend/app/planner.py`, `api/plans.py` | The Testing Agent: request in plain language -> validated plan -> runs one check at a time. |
| Adapters | `backend/app/testing/adapters/` | `schemathesis_adapter.py` (API), `locust_adapter.py` (performance), `ui_adapter.py` (UI), `security_adapter.py` + `security_parsers.py` (security scanners in containers). Same contract: `run(ctx) -> AdapterOutcome`. |
| Security | `backend/app/security.py`, `redact.py`, `audit.py` | Local user, secret encryption, request guard, secret redaction, audit log. |

## Request and job flow

1. The web app calls the API (for example `POST /products/github`).
2. The API validates, saves rows, and **enqueues a job** (`product.intake`). It returns at once.
3. A job-runner thread claims the job and runs its handler.
4. Handlers update rows as they go (`status`, `statusDetail`). The web app polls and shows progress.
5. Some handlers enqueue the next step (after intake, the sandbox may start: `sandbox.up`).

Job types today:

| Job | Handler | Enqueued by |
|---|---|---|
| `product.intake` | `products/service.py` `run_intake` | Registering a product |
| `product.discover` | `products/service.py` `run_discover` | "Re-analyse" |
| `sandbox.up` | `sandbox/service.py` `bring_up` | Auto-start after analysis, or "Start" |
| `testing.run` | `testing/service.py` `execute` | "Run" on a check |

Jobs that were running when the backend stopped are re-queued on start (up to 3 attempts). Cancel sets `cancel_requested`; long-running handlers poll it.

## Data model

```mermaid
erDiagram
  PRODUCT ||--o{ ASSESSMENT : "has"
  PRODUCT ||--o| SANDBOX : "runs in"
  PRODUCT ||--o{ TEST_RUN : "tested by"
  ASSESSMENT ||--o{ TEST_RUN : "groups"
  ASSESSMENT ||--o{ REPORT : "versions"
  TEST_RUN ||--o{ TEST_RESULT : "produces"
  PRODUCT ||--o{ JOB : "work for"
```

| Table | Key fields |
|---|---|
| `products` | name, source type, repository URL/ref, status (`queued`/`processing`/`ready`/`failed`), discovery JSON, optional live URL + authorisation |
| `assessments` | product, checks (list), owner email, verdict (set by `policy.py` with each report; cleared when a run starts) |
| `reports` | assessment, version, status, fingerprint of the results it was built from, verdict, reasons, HTML/PDF files with SHA-256, `stopped` (Finish now) |
| `sandboxes` | one per product: status, recipe, URL, container, started/expires |
| `test_runs` | product, assessment, capability (`api`/`performance`), status, options, tool + version, summary, metrics, artifacts |
| `test_results` | one normalised result: name, status, severity, expected/actual, reproduction, evidence |
| `jobs` | type, payload, status, attempts, cancel flag |
| `audit_log` | who did what, when, to which object |
| `users` | email, name, scrypt password hash, role (admin/tester/viewer), active |
| `user_sessions` | SHA-256 of the session token, user, last seen, expiry |
| `product_settings` | per-product app variables and test headers, encrypted |
| `settings` | key/value; secrets encrypted |

The database is PostgreSQL in Docker on this PC ([database.md](database.md)). Tables are managed with Alembic migrations (`backend/migrations/`), applied on start. Without `AGNOGUARD_DATABASE_URL` (tests), SQLite is used and tables are created from the models.

## Folders on disk

Everything lives under `backend/data/` (change with `AGNOGUARD_DATA_DIR`):

| Folder | Contents |
|---|---|
| `agnoguard.db` | The old SQLite database (kept as a backup after the move to PostgreSQL) |
| `backups/` | PostgreSQL backups (`python -m app.pgsetup --backup`) |
| `reports/<assessment>/` | Report versions (HTML, PDF) |
| `secret.key` | Key that encrypts stored secrets (API keys). Keep it private. |
| `uploads/` | ZIPs while they are being processed (deleted afterwards) |
| `workspaces/<product>/source/` | Extracted product source. Read, never executed on the host. |
| `sandbox/<product>/` | Generated Dockerfile, build log, app log |
| `evidence/<run>/` | Tool reports and logs for each test run (redacted, with SHA-256) |

## Frontend structure

| Folder | Contents |
|---|---|
| `src/api/` | `client.ts` (fetch + errors), `endpoints.ts` (every URL), `services.ts`, `queries.ts` (React Query hooks and polling) |
| `src/types/domain.ts` | TypeScript shapes of API responses |
| `src/features/home/` | Home: the three workflow steps and the latest result per product |
| `src/features/products/` | Products list, add-product dialog, product page, assessment card, report panel, sandbox card, live-URL card |
| `src/features/testing/` | Run dialogs, run page, runs list, Plan with AI |
| `src/features/settings/`, `users/`, `auth/` | Settings (read-only), users, sign-in |

Menu: Home, Products, Users (admin), Settings. Only pages that work; no placeholders.

Polling: a product page refreshes every 1.5 s while the source is being prepared, the sandbox is building or a check is running; a run page every 2 s while the run is active. Otherwise nothing polls.

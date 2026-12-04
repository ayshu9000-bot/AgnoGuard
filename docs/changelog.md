# Changelog

Newest first. Every change adds a line here and updates the matching doc.

## 2026-12-01

### Production targets: read-only, started by hand
- A live URL marked Production no longer blocks every check. UI, API and deployment checks show **Ready** and run read-only when a person starts them; they never start by themselves. Performance (load) and write requests are refused, even approved. → [security-model.md](security-model.md)

### Test login, deployments on real data, honest AI status
- **Test login** per product (Settings → Test Login): the browser and the Android emulator sign in first; a failed sign-in is reported as blocked, and pages that ask for a password with no login set are listed. → [ui-testing.md](ui-testing.md)
- **Deployments** page shows real plans, approvals, history, health checks and rollback; the made-up data is gone.
- Agents whose model calls all failed show **Done · AI not connected**; no silent fallback to a fake model when no AI key is set.

## 2026-11-27

### Gaps and limitations
- New [gaps-and-limitations.md](gaps-and-limitations.md): every known gap, checked against the code. Found: the QA, Security, DevOps Lead and Orchestrator agents return fixed output (the model's reply is ignored); deployment strategies and system health are simulated; OIDC, S3 storage and project memory exist but aren't connected.

### Ollama Cloud provider
- `AGNOGUARD_AI_PROVIDER=ollama`: Ollama Cloud works on every model path: explainer, planner and UI testing; the agent runtime (QA, Security, DevOps, Orchestrator, custom agents); the reasoning agents; the Browser Use relay. Also a per-agent provider choice and **Test key** in Settings. → [configuration.md](configuration.md)
- Security: the address must be `https://` (`http://` only for `localhost`); otherwise every path refuses before any key is sent. Provider errors never echo the key or the request. Ollama is subscription-billed, so no per-token cost is estimated.
- Fixed: `.env` had provider `openrouter` with an Ollama key and model `Ollama`, so the key was refused. Now `ollama` / `gpt-oss:120b`. The key is valid on Ollama Cloud, but its account returns HTTP 402 (no credit or plan) for every model.

### Log explanation on demand
- The failure explainer no longer runs by itself (`AGNOGUARD_AI_EXPLAIN_FAILURES` now defaults to false). **Explain** sits next to the logs, in the sandbox logs dialog and in the assessment's Sandbox Logs tab, when the sandbox has failed. No key: it says so. → [ai-explanations.md](ai-explanations.md)

### Agent registry and assessment agents
- Agent Studio registry is a table of every agent, built-in and custom (`GET /agents?scope=all`), with organization tabs and filters. → [agent-studio.md](agent-studio.md#registry)
- Product page, Agents tab: the whole registry with real per-assessment status (`GET /assessments/{id}/agents`) and a configuration drawer showing the exact version used. Fixed: only two agents were visible (the table was clipped by a fixed-height card).
- Configuration versions for built-in agents too (`GET /agents/{id}/versions`). Each plan records the version and prompt hash of every agent it selects.
- The Orchestrator runs only the organizations the request asks for (whole-word matching; "complete QA testing" is QA, "complete product assessment" is everything). Others are recorded as `agent.skipped`; the verdict lists what was not assessed.
- New live events: `agent.started`, `agent.failed`, `tool.started`, `tool.executed`, `model.invoked` (metadata only, never prompts or replies; marked `simulated` without an AI key).
- Fixed: the evidence audit was reported as the Policy Engine, the sandbox check as the DevOps Lead, and discovery as the Testing Agent (which never ran).
- Fixed: a security scan that could not run (no Docker) was recorded as passed and could give PASS. It is now "not run", and the verdict is INCONCLUSIVE.

### Sandbox runtime choice (Part 2, increment 4)
- `AGNOGUARD_SANDBOX_RUNTIME` = `docker` (default, no change), `auto` (gVisor where installed and compatible) or `gvisor` (required, no fallback). Benchmark script `backend/scripts/benchmark_sandbox.py`. gVisor itself is not tested: it isn't installed on this PC. → [sandbox.md](sandbox.md#sandbox-runtime-docker-or-gvisor-increment-4)

## 2026-11-24

### Reverted to yesterday's design
- All styling tokens, components, layouts, and palettes have been reverted back to yesterday's design (2026-11-23).
- Restored original tailwind.config.ts, index.css, buttons, cards, dialogs, forms, navigation bar, top bar, logo, and metrics.
- Removed experimental Scan screens and choice cards. The navigation keeps only the clean working pages from yesterday: Overview, Products, Testing, Security, Deployment, Reports, Agent Studio, Users, Settings.

## 2026-11-23

### Browser verification of the agent screens (real Chrome)
- Registry, Configuration, Runs, permissions (admin, tester, viewer), phone and tablet layouts, loading and error states: 72 checks in a real Chrome against an isolated backend, 72 passed. Looking at the screens found 4 real defects, now fixed: `Saved 6 hours ago` after saving (the config endpoint sent a time without a timezone), a running run still showing `Detail: Queued`, agent names cut off while the side panel is open, and the Agent Studio tab bar clipped on a phone. The history list now refreshes the moment a run finishes.

### Agent platform reliability pass
- **No more invented plans.** The Testing Agent's reply is validated strictly; anything invalid fails the run as `AI_OUTPUT_INVALID` (problems by field, original reply kept and scrubbed, cost recorded). Provider errors have their own codes (`MODEL_*`). → [agent-studio.md](agent-studio.md#runs-execution-and-monitoring)
- **Runs always end:** an error during setup now fails the run (`SETUP_ERROR`) instead of leaving it `running`; at startup, runs whose job ended or was lost are failed (`ORPHANED`).
- **One global config per agent is now enforced** by the database (migration 0005, partial unique index); a save that loses a race updates the other row.
- **Sandbox:** a Windows file lock on the temporary secrets file (`app.env`) no longer fails a build: it is retried, and blanked if it stays locked.
- **Migrations 0003 to 0005 verified** on PostgreSQL: from 0002 with records, constraints, links, cascade, downgrade and upgrade; and on a copy of a real database (every existing table identical). `tests/test_agent_migrations.py` (5), `tests/test_agent_reliability.py` (29).
- **Docs:** how to run a second backend safely and why not to set a variable to an empty string in PowerShell. → [database.md](database.md#migrations)

### Agent Execution and Monitoring
- **Runs tab:** start an available agent (input form from its own schema, duplicate-safe), watch history and a run's state, times, duration, output (advisory), error and every tool call. Viewers read only. → [agent-studio.md](agent-studio.md#runs-execution-and-monitoring)
- **Backend, in the agent platform:** every state change is one conditional update, so a cancel is never overwritten by a late completion (or a timeout by a finish); a cancelled queued run never starts; a run left running by a restart ends Interrupted. Run time limit (600 s), active-run limit (5, then 429), input validated against the agent's schema, idempotency per person and agent (unique constraint, migration 0004, race-safe), disabled/planned/unimplemented agents refused, secrets (patterns and the product's own) removed from stored and shown output, start and cancel audited, agents can only report completed or failed.
- **Fixed:** the runtime gave the filesystem tool a relative folder name instead of the product's real source folder. New: `GET /agents/{id}`, `GET /agent-runs` (history). 23 backend tests (`test_agent_runs.py`), 10 frontend tests.

### Agent Configuration
- **Configuration tab** (admins only) in an agent's details: Enabled, Provider, Model, Temperature, Max tokens, Timeout, for all products or one product. Shows Unsaved changes / Saved / Defaults; Save, Cancel, Defaults. → [agent-studio.md](agent-studio.md#configuration)
- **Backend, in the agent platform:** saved settings are now really applied (before, only provider and model were read, and a global config was never matched). Disabled agents can't be started and show as Disabled in the registry. Config API validates values, 404s unknown agents and products, and is audited. 14 backend tests (`test_agent_config.py`), 6 frontend tests.

### Agent Registry
- **Agents tab is now a registry:** search, category and status filters with counts, Available / Disabled / Planned, Enabled / Disabled, and a details panel (address-linked, full screen on a phone). Real data from GET /agents only. → [agent-studio.md](agent-studio.md#registry)
- Gaps documented, not invented: provider, model, tools, capabilities and unnable are not in the API. 8 tests (egistry.test.ts).

### Live build view
- **Build panel** on the right of the product page while the app builds or starts, and after a failure: each step with its time, the build output as it is written (refreshed every 1.5 s, follows the end), and a timer. → [sandbox.md](sandbox.md#live-view-of-a-build)
- **GET /products/{id}/sandbox/activity** and a step trail written by the sandbox (ctivity.log). Secrets are redacted. Test added to 	ests/test_sandbox.py.

### Workflow canvas (n8n style)
- **One Workflow tab replaces Pipeline and Builder.** Start, a node per check, Verdict. Green dot: next step runs if it passed. Red dot: if it did not pass. Delete a line to make a step Always. Order comes from the connections, loops are refused. It edits the real workflow; Save writes to the engine.
- Nodes show live state (Ready, Running, Done, Failed, Approval, Off); Verdict shows the report result. Side panel: On/Off and the condition as a list. Layout buttons kept.
- Removed the draft Builder and its code. Tabs: Agents, Workflow, Live. 7 new tests (graph.test.ts).

### Frontend: clear flow, working pages only
- **Sidebar shows only working pages:** Overview, Products, Testing, Security, Deployment, Reports, Agent Studio, Users, Settings. Ten placeholder pages removed.
- **New pages:** Testing, Security (with open findings), Deployment, Reports. Runs and reports across products; the top-bar product selector filters them.
- **`GET /findings` is real** (failed results of the latest runs). **`GET /test-runs`** lists runs across products. → [api-contract.md](api-contract.md)
- Overview: dead "New assessment" removed; "Add product" instead. Top-bar status is real. Notifications bell and email claims removed. Descriptions removed from cards, empty states and Live.
- API test dialog: skip paths one per line, "Follow links" option. "Finish now" uses the app dialog. Each page has its own tab title.
- 3 backend tests (`tests/test_findings.py`).

### Frontend audit
- Full audit of every screen: 5 of 15 sidebar items work, 10 are placeholders; 8 misleading items and 12 small ones listed. → [frontend-audit.md](frontend-audit.md)
- Fixed: API test header counts now include the linked-call results.

### Pipeline: layouts and plain labels
- **Layout buttons** in Agent Studio → Pipeline: Standard, Quick (API and Security), Security first, Stop early (each check runs only if the one before passed). They only fill the editor; nothing changes until Save. Checks that already ran stay on. → [workflows.md](workflows.md#layouts)
- Step status is in plain words ("Will run", "Finished", "Can't run yet") instead of internal names.
- **API Action Agent built** (Bedrock-inspired). Part of the API check: from the OpenAPI spec it finds list and item pairs (`GET /products` and `GET /products/{id}`), takes a real id from the list, and requests the item. Fails if the item is not found or has another id. Empty list is Skipped, never Passed. GET only; sends no data; on by default (option `chainCalls`). Creating and deleting data is not built. → [api-testing.md](api-testing.md#linked-calls)
- **Builder rebuilt, simpler.** Only real components (3 agents, 5 checks, Evidence, Policy Engine), a short guide per step, 3 starting templates, plain checks before saving. MCP, logic, approval and the unbuilt agents are gone. Still a draft: nothing runs it. The earlier builder code was lost when deleted (no git history); this is a new version. Tabs are now Agents, Pipeline, Builder, Live.

### Production plan; keeping it running (P1, part 1)
- New plan to production on this PC: seven steps, with the workflow design (an editable pipeline of allowed step types). → [roadmap.md](roadmap.md#plan-production-ready-on-this-pc-set-2026-11-23)
- **Daily database backup** while AgnoGuard runs: when the newest is over 24 h old; the last 7 kept; only its own files deleted; failures retried after an hour and audited. → [database.md](database.md#backups)
- **`GET /health`** for start-up scripts and monitors: no sign-in, only ok or not ok.
- Still to do in P1: logs to a file, free-disk warning in the UI, start with Windows.

### Agent Studio on real data; workflows
- **Agents tab** (first): every agent with its state and one rule. Built: Testing Agent, UI Journey Agent, Failure Explainer, Orchestrator, Policy Engine. Planned, inspired by AWS: Remediation (Amazon Q), Upgrade, Developer, Reachability (Inspector), API Action (Bedrock), Ops (DevOps Guru). Planned ones are listed, never run. `/agents` is now real; the Overview's Agent activity shows it too. → [agent-studio.md](agent-studio.md)
- **Pipeline tab:** order, on/off and "run if" for a product's checks. Needs-approval steps are marked and never start by themselves.
- **Workflow engine** (`/assessments/{id}/workflow`): the orchestrator follows it; a skipped check is shown as skipped, listed in the report as not applicable, never a pass. Only allowed fields; limits and approvals unchanged. → [workflows.md](workflows.md)
- **Live Execution is real:** `GET /assessments/{id}/events` streams events built from real runs, findings and the report, and ends when done. The Studio accepts every event it sends (tested).
- Kept: Workflow Builder (canvas) as a draft tool; it can't run anything yet.
- New: migration `0002` (`assessments.workflow`). Applied on the next backend start.
- Verified: 38 new backend tests, 8 new frontend tests. The autorun test caught a real bug (a missing default option crashed the assessment view); fixed with a test. Not clicked through in a browser.

### Menus restored (on request)
- The simplified frontend (commit `e57585b`) was reverted at your request: the full menu is back (Overview, Agent Studio, and the other pages), with the old Overview, Products list, Add product and product page.
- Backend: the `/assessments` list and the `/agents` and `/findings` endpoints those pages use are back. `/health` and the daily backup stay.

### PostgreSQL on this PC
- Decision: AgnoGuard stays on this PC and uses **PostgreSQL** instead of SQLite. → [database.md](database.md)
- PostgreSQL 16 (`postgres:16.6-alpine`, pinned) runs in Docker as `agnoguard-postgres`:
  - reachable on `127.0.0.1:5433` only, with its data in the Docker volume `agnoguard-pgdata` on D:;
  - restarts with Docker Desktop, and the backend starts it if it's stopped;
  - random password, kept in `backend/.env` only (`AGNOGUARD_DATABASE_URL`).
- One-time setup: `uv run python -m app.pgsetup`. Your data was moved on 2026-11-23: 762 rows, every table's count matched. The old SQLite file is kept, plus a copy `data/agnoguard-before-postgres-20261123.db`.
- **Migrations** (Alembic, `backend/migrations/`), applied on start: new columns no longer need a fresh database. A test fails if a model changes without a migration.
- **Backups**: `uv run python -m app.pgsetup --backup` writes `data/backups/*.dump`. A restore into a scratch database was checked.
- Tests never touch the real database: SQLite by default, or a fresh, dropped-afterwards PostgreSQL database with `AGNOGUARD_TEST_POSTGRES_URL`. The whole suite passes on both.
- `test_results.code` widened to 80 characters (Semgrep rule ids are up to 60; SQLite never enforced the limit, PostgreSQL does).
- New: `psycopg[binary]==3.3.9`, `alembic==1.20.1`. Docker Desktop must be running before AgnoGuard starts; `start-agnoguard` now waits up to 60 s for the backend.

### Sandboxes have no internet
- The running app and its databases can't reach the internet any more. The build still can (`pip`, `npm`). → [sandbox.md](sandbox.md#no-internet)
- How it works:
  - they sit on a per-sandbox Docker network marked internal;
  - a tiny relay (`alpine/socat:1.8.0.0`, pinned by digest, locked down) is the only way in, from `127.0.0.1`.
  - The test tools didn't change.
- Apps that call outside services (payments, AI APIs) fail in the sandbox: use a staging Live URL, or `AGNOGUARD_SANDBOX_INTERNET=true`.
- Verified with real Docker:
  - an app with Redis reached its database, but not `1.1.1.1` or `example.com`;
  - the real browser UI test and the API test ran through the relay;
  - the network was removed with the sandbox.

### Verdict and report (Phase 11)
- Each assessment now ends with a **verdict**: **PASS**, **FAIL** or **INCONCLUSIVE**, from fixed rules (`policy.py`), never AI. → [reports.md](reports.md)
  - FAIL: a finding at high or above (`AGNOGUARD_POLICY_FAIL_SEVERITY`). A finding without a severity counts as high.
  - INCONCLUSIVE: any check blocked, errored, cancelled, undecided or never run. These never count as passed.
  - Findings below the fail level are listed but don't fail.
- A **report** is built by itself when every check has ended (or the app's build failed): HTML and PDF, with verdict and reasons, each check, findings by severity, what wasn't covered, and every evidence file with SHA-256. Each version is kept.
- **Finish now** on the Assessment card: stops the running check, starts nothing more, builds the report (unrun checks are "not tested"). **Rebuild** makes a new version.
- The Report step and the message line show the verdict. A new run clears it until the next report.
- Backstop time limit per check: `AGNOGUARD_CHECK_TIMEOUT_MINUTES` (90). Over it, the run is stopped and ends cancelled.
- Safety:
  - every text in the report is redacted before it's escaped into HTML;
  - the page forbids scripts and network, and is served with a sandboxing CSP;
  - the PDF is printed by Chromium in the browser container with no network and no JavaScript.
- New `.env` settings: `AGNOGUARD_POLICY_FAIL_SEVERITY`, `AGNOGUARD_REPORT_PDF`, `AGNOGUARD_CHECK_TIMEOUT_MINUTES`. New table `reports` (created on start; existing databases keep working).
- Fix, found in a live run: redacting the finished HTML let an `Authorization:` pattern run past an escaped quote and swallow the rest of the page (the **Not covered** section was missing). Fields are now redacted as plain text before escaping; the page only gets exact secret values removed. Test added.
- Verified:
  - 16 tests, including a real Schemathesis run giving FAIL and a real PDF from the browser container;
  - live on this machine: a failed QwenPaw build gave INCONCLUSIVE automatically; vuln-bank's report gave FAIL (15 critical, 3 high, 30 medium from the API check; UI incomplete because the AI account had no credit; performance passed), with HTML and PDF.

### Deployment readiness (Phase 9)
- The **Deployment** check now runs: the app answers, has a health endpoint, and the repository has a Dockerfile (linted with Hadolint), .dockerignore, pinned dependencies, documented environment variables, CI, tests and a README. Each gap says what to do. -> [deployment-readiness.md](deployment-readiness.md)
- Needs a running app; starts by itself after Performance. Refused on Production targets. Read-only requests. Nothing is deployed.
- Things that could not be judged are Skipped, a linter that cannot run is an error; none count as passed.
- The Testing Agent can now plan Deployment checks too (up to 5 items).
- New [manual-test-checklist.md](manual-test-checklist.md): what to test by hand.
- Verified with real runs (a real Hadolint container found the latest tag) and 9 tests.

## 2026-11-22

### Testing Agent (Phase 10): test by describing it
- New **Plan with AI** card on the product page. Say in plain language what to test (flows, load, security); the AI writes a plan of up to four checks, you approve it, and AgnoGuard runs the checks one at a time. → [testing-agent.md](testing-agent.md)
- Each flow you mention becomes a goal for the UI check's AI visitor; load wording becomes users and duration; requests the checks can't cover (mobile apps, real payments, gRPC) are listed under **Not planned** with the reason.
- **The AI only proposes.** Its reply is validated against a fixed schema; only known checks and allow-listed settings are kept; every setting goes through the same option models and hard limits as a manual run. Out-of-limit values fall back to defaults and the row says so. Approval is computed from the settings, never taken from the AI, and the plan is refused (422) without it.
- Repository text never goes to the AI, only structural facts; the request is redacted first. Plan actions are audited.
- New table `test_plans` and endpoints `/products/{id}/plans`, `/plans/{id}`, `/plans/{id}/run`, `/plans/{id}/cancel`. Runs started by a plan are ordinary runs.
- Verified with a scripted model (11 tests). **Not verified with a live model:** the AI account had no credit (402) when this was built.

### Security checks (Phase 8)
- The **Security** check now runs: Semgrep (code), Gitleaks (secrets), OSV-Scanner and Trivy (dependencies, configuration), and an optional passive ZAP baseline scan of the running app. → [security-testing.md](security-testing.md)
- Needs **no sandbox and no Live URL**: it reads the source, so libraries and desktop apps are scanned too. Starts by itself when the source is ready (last in the order); turn off with `AGNOGUARD_AUTO_SECURITY_SCAN=false`. Also **Run** with a scan picker on the product page.
- Each scanner runs in its own locked-down container (no mounts, capabilities dropped, source copied in). Gitleaks has no network. Product code is never executed.
- Findings show severity, rule, where, and how to fix. The same vulnerability from two tools is listed once. A scanner that can't run is an error, never a pass.
- Reports are scrubbed before they're stored (Semgrep source lines, Trivy snippets, ZAP response evidence, Gitleaks `--redact`); a test plants a secret and checks it isn't in any stored file.
- Auto-run now also starts when a product finishes analysis (needed for checks that don't wait for an app).
- Verified with real Docker runs: planted secret, unsafe code, vulnerable packages and a Dockerfile problem were all found; ZAP ran against a live local app.
- New doc: [ai-agents.md](ai-agents.md), the AI agents to add next and the rules they follow.
- Tests: Security is now **ready** where earlier tests expected it to be not available.

## 2026-11-20

### UI testing: AI journeys (Phase 7b)
- The UI check now also runs **AI journeys**: the AI model from `backend/.env` (OpenRouter) uses the app like a visitor, one checked step at a time (click, fill, select, back). It plans up to 3 journeys from discovery and the crawl, or uses the ones you type in the Run dialog. → [ui-testing.md](ui-testing.md#part-2-ai-journeys)
- **Forms are sent only with approval:** "Allow form submits" plus the approval tick; otherwise the run is refused with 422. Without approval, a submit click ends the journey as "needs approval" (inconclusive) and never reaches the browser.
- New **network guard** in the browser, for the crawl too: data-changing requests (POST, PUT, DELETE, …) are stopped unless approved, and even then go only to the app. They're listed as "Requests stopped", not counted as failures.
- **The AI doesn't decide failures:** a journey fails only on what the browser saw (HTTP errors, JavaScript errors, failed requests to the app). Stuck, limits and AI errors are inconclusive.
- The AI key stays in the backend. The AI gets redacted page text and element lists, never screenshots. Page content is treated as untrusted.
- Each journey has numbered steps and a screenshot after every step; the steps are saved to `ui-journeys.json`. The run page shows journeys passed.
- We use our own step loop, not the Browser Use library, so the key stays out of the browser container and every AI step is checked first.
- New `.env` settings: `AGNOGUARD_AUTO_UI_JOURNEYS` (true), `AGNOGUARD_AUTO_UI_JOURNEY_COUNT` (3). No key → "AI journeys · skipped".
- AI calls now go through one shared client (`app/ai_client.py`), also used by the failure explanations.
- Verified:
  - real sandbox and real browser with a scripted AI: without approval the order form never reached the app; with approval the app's 500 failed the journey;
  - one live run with the real OpenRouter model: 2 journeys. One passed. On the other, the AI tried to submit a form and AgnoGuard stopped it.

### UI testing (Phase 7a)
- The **UI** check now runs: a browser opens the app's pages, follows its links and reports pages that don't load, return HTTP errors, throw JavaScript errors or have failed requests. One screenshot per page. → [ui-testing.md](ui-testing.md)
- The browser runs in its own locked-down container, never on the host. It never submits forms and skips data-changing links (logout, delete, …). Test-login headers go only to the app.
- Runs by itself in an assessment (after API, before performance), or with **Run** (pages limit, start path). New `.env` setting: `AGNOGUARD_AUTO_UI_PAGES` (15).
- Run page: pages, broken pages, JS errors, failed requests, forms, and the screenshot inside each result.
- UI is also reported as not applicable for desktop apps.
- Fix, found in the first real run: Microsoft's Playwright image has the browsers but not the Python package. AgnoGuard now builds `agnoguard/ui-browser:1.49.1` once (base pinned by digest, plus `playwright==1.49.1`).
- The base image is the Ubuntu 22.04 (`jammy`) variant. The 24.04 copy had been damaged when C: filled up (an empty system library), and Docker kept reusing the broken layer.
- Verified with a real end-to-end run: real site in the sandbox, real browser, real screenshots. → [ui-testing.md](ui-testing.md#verified)

### Docker moved to D:
- Docker Desktop's data (`docker_data.vhdx`, 10.7 GB) moved from C: to `D:\DockerData\wsl`. `%LOCALAPPDATA%\Docker\wsl` is now a link (junction) to it, so Docker Desktop needs no setting change. C: had 0 bytes free, which had made Docker's storage read-only. All images were kept.

### Sign-in and roles
- Everyone signs in with email and password. First run shows **Create the admin account**. → [users-and-roles.md](users-and-roles.md)
- Roles: **admin** (everything + users), **tester** (add products, run checks), **viewer** (read only). Enforced by the backend on every request; the UI hides what a role can't do.
- New **Users** page (admins): add, change role, new password, turn off, delete. Always at least one active admin.
- User menu: **Password** and **Sign out**.
- One shared workspace: every signed-in user sees all products and runs (before, products were tied to the single local admin).
- Security: scrypt passwords, `HttpOnly` + `SameSite=Strict` session cookie stored only as a hash, 12 h idle / 7 day limit, wrong-password limit, sign-in events in the audit log. New `.env` settings: `AGNOGUARD_SESSION_IDLE_HOURS`, `AGNOGUARD_SESSION_MAX_DAYS`, `AGNOGUARD_COOKIE_SECURE`.

### Fewer projects that can't be tested
From [limitations.md](limitations.md).
- **App settings** on the product page: **Environment** (variables and secrets for the app, e.g. `GEMINI_API_KEY`; variables the code reads are suggested) and **Test login** (a header such as `Authorization` or `X-Api-Key`, sent with every API and performance test request). Stored encrypted; secret values are never returned, logged or stored in evidence. → [sandbox.md](sandbox.md)
- **Language versions** from the project (`.python-version`, `runtime.txt`, `Pipfile`, `pyproject.toml`, `setup.py`, `.nvmrc`, `.node-version`, `volta`, `engines`): Python 3.8–3.13, Node 12–22, pinned. Python 2 is refused clearly. → [sandbox.md](sandbox.md#how-the-app-is-built)
- **Compatibility mode:** a Python build that fails with a known old-package error is retried once with Python 3.8 and older build tools.
- **Databases next to the app:** PostgreSQL, MySQL, MongoDB and Redis, detected from dependencies, Django settings and PHP connect calls. Reachable at `localhost`, sockets shared, `.sql` dumps in the repo loaded, connection details given to the app. → [sandbox.md](sandbox.md#databases-next-to-the-app)
- **Django:** `migrate` runs before `runserver`.
- Fix (found live with a PHP shop): the first MySQL start hung on "Starting MySQL" forever. `docker create` was silently downloading the 600 MB image and hit its 60 s limit, and the error left the sandbox in "starting". Database images are now downloaded first ("Downloading MySQL", build time limit), Docker timeouts become clear failures, and no unexpected error can leave a sandbox stuck. → [sandbox.md](sandbox.md#databases-next-to-the-app)
- Fix: MySQL's first start (loading time zones and the shop's `.sql` dump on 0.5 CPU) took longer than the 120 s ready limit. Time-zone loading is skipped, and the limit is 300 s (`AGNOGUARD_SANDBOX_DB_READY_TIMEOUT_S`).

### AI explains build failures to the owner
Found with a real Django repo (`Final-Senior-Year-Project-`): "Build failed · see logs" with no clue why.
- New: when the sandbox fails, the AI model reads the redacted log end and writes a short explanation for the owner (title, cause, the log line, fix steps, and whether the fix is in the repo or AgnoGuard). Shown on the Sandbox card with **Explain again**; the Assessment message uses its title. Advisory only. → [ai-explanations.md](ai-explanations.md)
- Fix: Python builds now install `git` when requirements use `git+https://…` (the first cause of that repo's failure), and compilers/headers for `mysqlclient` and `psycopg2`. → [sandbox.md](sandbox.md)
- **Test key** now also checks that the configured model exists. The saved model `anthropic/claude-3.5-sonnet` had been retired on OpenRouter (404); `.env` switched to `anthropic/claude-sonnet-4.5`. Clear messages for retired models, refused keys and no credit.
- Tests never use the real keys from `backend/.env`.
- The buggy test API now declares `item_id ≥ 0`, so the planted crash at 0 is found deterministically instead of depending on machine speed.

## 2026-11-19

### Blocked runs explain themselves
- The run page now explains blocked runs in plain words (e.g. what "No API spec found" means and what to do) and hides the "approved" line when nothing was sent. → [api-testing.md](api-testing.md#what-is-an-openapi-spec)

### Settings in `backend/.env`; Git and CI
- The AI provider, model and key now come from `backend/.env` (`AGNOGUARD_AI_*`), not the Settings page. The key saved earlier in the database was moved into `.env` and removed from the database. The API can no longer set or delete the key. → [configuration.md](configuration.md)
- `backend/.env.example` documents every option: upload size and limits, GitHub token, sandbox memory/CPU/time limits, automatic test lengths. `start-agnoguard.cmd` creates `.env` from it on first run.
- New: `AGNOGUARD_GITHUB_TOKEN` for private repos and a 5000/hour GitHub limit. New: `AGNOGUARD_AUTO_API_SECONDS`, `AUTO_PERF_USERS`, `AUTO_PERF_SECONDS`.
- Settings page is read-only: shows the AI model (with Test key) and every limit with its `.env` name. Add product reads the upload limit from the backend.
- Project is now a Git repository (`main`), with `.gitignore`, `.gitattributes` and a GitHub Actions CI workflow (backend tests, frontend types/tests/build). → [development.md](development.md#git-and-ci)

### Docs
- New [production-readiness.md](production-readiness.md): readiness by use, limitations, prioritised improvements, checklist.

### Checks start by themselves; the card says what to do
Users reported testing "stopping in the middle". Cause: the flow waited for a manual **Run** after Build, and blocked states didn't say what to do.
- Checks now start automatically once the app is reachable: API, then Performance, one at a time, safe defaults only, once per assessment. → [assessments.md](assessments.md#automatic-runs)
- New message line at the top of the Assessment card (`assessment.next`): what's happening or the exact next action. → [workflow.md](workflow.md#the-message-line)
- New [user-guide.md](user-guide.md) with a "when it doesn't move" table.
- Plain PHP sites (`index.php`) are recognised as web apps and run on Apache (`php:8.3.14-apache`, no database). Laravel is reported as not supported yet. → [sandbox.md](sandbox.md)
- Verified live: a PHP shop from GitHub went Fetch → Analyse → Build (90 s) → API (blocked: no spec) → Performance (570 requests, p95 44 ms, 0 errors) with no clicks.

### Apps in subfolders, Flask, desktop apps
Found with two real repos: a Flask chatbot in a subfolder without `requirements.txt` ("Can't tell how to start this app"), and a Tkinter desktop program (shown as "Library" with a red Build step).
- Discovery reads Python `import` lines: Flask, Streamlit and GUI toolkits are recognised without a requirements file. New app type `desktop`. A backend serving HTML templates counts as full-stack. → [product-intake.md](product-intake.md)
- Sandbox finds the app's folder (root or a subfolder up to two levels deep) and builds from there. New recipes: Flask, Streamlit, static HTML site. Without `requirements.txt`, packages are taken from imports (mapped to pip names). → [sandbox.md](sandbox.md)
- Desktop apps and libraries: checks skipped with a clear reason, no sandbox started, Sandbox card shows "Not needed", Build and Run checks steps show "skipped" instead of red/green. → [assessments.md](assessments.md)
- Verified live: the Flask chatbot now builds and runs (home page 200; performance 146 requests, p95 58 ms, 0 errors; API honestly blocked: Flask has no OpenAPI spec).

### Phase 6: performance testing (Locust)
- Added Locust 2.47.0 (pinned) and `LocustAdapter` with AgnoGuard's own GET-only locustfile, endpoint choice from the API spec, load limits, approval above normal load, safety stop at > 50% errors. → [performance-testing.md](performance-testing.md)
- Performance check is now runnable from the Assessment card ("Run" → load preset, paths, p95 threshold). Run page shows requests, req/s, p95, error rate and a per-endpoint table.
- Approval is now decided per check by its options (`needs_approval()`), so API and performance share one rule.

### Add-product flow
- GitHub links: accept links without `https://`, with `www.`, `.git`, `git@github.com:`, query strings, and links to a branch, folder or file. A folder link analyses just that folder. → [product-intake.md](product-intake.md)
- Clear errors: empty repository ("Push some code to it first"), wrong branch (lists the real branches), GitHub hourly limit (with the time to retry). Previously an empty repo showed "Branch or tag 'main' not found".
- The "Type" step is back to one choice (Full assessment, Testing, Security, Deployment readiness) instead of ticking UI/API/Performance separately. → [assessments.md](assessments.md)

### Sandbox fixes
- Deleting a product while its sandbox builds now cancels the build cleanly (previously the job crashed).
- Containers carry an instance label; startup cleanup only removes this installation's containers (a test run could previously remove real sandboxes).
- New setting `AGNOGUARD_SANDBOX_AUTOSTART`; off during tests.
- Docker calls get `ProgramFiles`/`ProgramData` and the CLI folder on PATH (fixes "buildx missing" and "docker-credential-desktop not found").

### Phase 5: sandbox (Docker)
- Build recipes (repo Dockerfile, generated Node and Python), locked-down containers, health check, 30-minute lifetime, logs, cleanup. API and performance checks use the sandbox URL when no live URL is set. → [sandbox.md](sandbox.md)
- Verified with Docker 29.9.3: real build in ~10 s, container limits confirmed with `docker inspect`.

### Phase 4: assessments and the new flow
- Add product became three steps (source, type, owner email). New `assessments` table; product page shows progress steps and per-check states; "Live URL" is now optional. → [assessments.md](assessments.md), [workflow.md](workflow.md)

### Phase 3: API testing (Schemathesis)
- Schemathesis 4.33.4 adapter, evidence store, run page. → [api-testing.md](api-testing.md)


- Sandbox hardening audit (Part 2, increment 1): Postgres container gets CPU and pids limits; new baseline test covers every container builder. See `sandbox.md`.
- Tool executor: agents can no longer self-approve, allowlist enforced in the executor, nested secrets redacted in audit records. See `security-model.md`.
- Optional egress allowlist proxy for scanners (AGNOGUARD_SCANNER_EGRESS_PROXY, off by default). See sandbox.md.

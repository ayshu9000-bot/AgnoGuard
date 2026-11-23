# Testing Agent: test by describing it

Instead of picking checks and settings, you say in your own words what to test. The AI turns that into a plan, you approve it, and AgnoGuard runs it.

> "Check that people can sign up, log in and place an order, and that it copes with 50 users. Also make sure no secrets are in the code."

On the product page: **Plan with AI** → type the request → **Make plan**.

## What you get

A plan of up to five checks, in this order: API, UI, Performance, Deployment, Security. Each row says what will run and why.

| Part | Example |
|---|---|
| UI flows | Each flow you mention becomes a sentence the AI visitor follows: "Sign up, log in and open the profile page" |
| API | Endpoint tests from the OpenAPI spec, read-only unless you ask for writes |
| Performance | "50 users for a minute" becomes users and duration, with the same caps as a manual run |
| Deployment | Health endpoint, Dockerfile, pinned dependencies, CI, tests, README |
| Security | Secrets, code, dependencies, configuration, and optionally the running app |
| **Not planned** | Things AgnoGuard can't test (a mobile app, real payments, gRPC), with the reason. They are never faked |

Then **Run plan**. Checks run one at a time, each row shows its status and links to its run. **Stop** ends the plan and the running check.

## What needs your approval

Rows marked **Needs approval** send data-changing requests or above-normal load: state-changing API tests, form submits in flows, more than 20 users or 120 seconds. Tick the approval to run the plan; without it the plan is refused (422). The AI can't approve anything.

## The app must be running first

UI, API and Performance need the sandbox or a Live URL. If the app isn't up, **Run plan** says so and nothing starts. Security needs only the source.

## How it stays safe

- **The AI only proposes.** Its reply must be JSON that fits a fixed schema. Anything else is thrown away.
- **Only known checks, only allowed settings.** Each setting is checked by the same option models and hard limits as a manual run. If the AI asks for more than allowed (5000 users), that item falls back to the default settings and the row says so.
- **Approval is computed by AgnoGuard** from the settings, never taken from the AI.
- **Repository text never goes to the AI.** It gets structural facts only (languages, frameworks, counts, what can run). Your request is redacted first (keys, tokens).
- **Your text can't change the rules.** The prompt tells the model to treat it as a description to plan from. Even if it fails, the validator limits what any plan can do.
- **The AI never decides results.** Checks, evidence and the fixed policy verdict ([reports.md](reports.md)) decide pass or fail.
- **Audited:** plan created, run, cancelled, and every run a plan starts.

## Limits

- Needs an AI key in `backend/.env` (`AGNOGUARD_AI_API_KEY`). Without one: "Planning needs an AI key". With an empty account: "No credit left on the AI account".
- One plan at a time per product. A plan waits if another check is already running, then continues when it ends.
- One item per check type. Several flows go into one UI item as goals (up to 5).
- A restart of the API while a plan runs stops the running check; the plan stays "running" until you press Stop.
- The plan is only as good as the model. Read it before approving. The plan shows what will run, not whether the app is good.
- Runs started by a plan count toward the assessment's verdict like any other run ([reports.md](reports.md)).

## API

| Endpoint | Purpose |
|---|---|
| `POST /products/{id}/plans` `{ request }` | Start a plan (status `drafting`), returns the plan |
| `GET /products/{id}/plans` | Latest 10 plans |
| `GET /plans/{id}` | One plan |
| `POST /plans/{id}/run` `{ approved }` | Approve and start (409 if the app isn't running, 422 if approval is missing) |
| `POST /plans/{id}/cancel` | Stop or discard |

Plan statuses: `drafting` → `ready` → `running` → `done`; or `failed`, `cancelled`. Item statuses: `planned`, `running`, `done`, `failed`, `blocked`, `skipped`, `cancelled`. **Blocked is never done.**

## Why one agent and not many

The agents list in [ai-agents.md](ai-agents.md) has many ideas, but the best first design is **one planner plus the existing, deterministic tools**. The planner chooses; the tools (Schemathesis, Locust, Playwright, scanners) do the work and produce the evidence; fixed code validates everything between them. More agents (triage, fixes, report writer) are added after this one, on the same rules.

## Verified

- Tests with a scripted model (`backend/tests/test_planner.py`): invented checks and non-allowed settings are dropped, out-of-limit numbers fall back to defaults, approval comes from the settings, a request that fits nothing fails with a reason, a plan runs items one at a time and ends "done" with a blocked item shown as blocked, a plan can be stopped.
- **Not yet verified with a live model:** the AI account in `backend/.env` had no credit when this was built. Try a request after topping it up, and tell us if the plans are off.

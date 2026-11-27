# API contract

Base URL: `/api/v1` (the frontend proxies it to `http://127.0.0.1:8000`). Interactive docs: `http://127.0.0.1:8000/docs`.

## Conventions

| Topic | Rule |
|---|---|
| Field names | camelCase in JSON |
| Lists | `{ "items": [...], "total": n }` |
| Errors | `{ "detail": "message" }`; validation errors `{ "detail": [{ "msg": ... }] }` |
| Status codes | 201 created · 204 deleted · 401 not signed in · 403 role doesn't allow it · 404 not found · 409 conflict (busy, not ready, blocked) · 413 too large · 422 invalid input or approval missing |
| Writes | Must send header `X-AgnoGuard-Client: web` (403 otherwise) |
| Sign-in | Session cookie from `POST /auth/login`. Without it: 401. A viewer's POST/PUT/DELETE: 403. Endpoints: [users-and-roles.md](users-and-roles.md#api) |
| Times | ISO 8601, UTC |
| Endpoint registry | Every path the UI uses is in `frontend/src/api/endpoints.ts` |

## Platform

| Method & path | Returns |
|---|---|
| `GET /agents` | `items`: every agent: `id`, `name`, `category`, `state` (`running`, `idle`, `disabled`), `currentObjective`, `productName`, `lastEvent`, `built`, `usesAi`, `summary`, `rule`, `inspiredBy`. Planned agents are `built: false` |
| `GET /health` | No sign-in. `{ status: "ok" \| "down", database, jobs }`: 200 when the database answers and the job runner is alive, else 503. Nothing else is revealed |
| `GET /me` | Signed-in user: `id`, `displayName`, `email`, `roles` (`["admin"]`, `["tester"]` or `["viewer"]`) |
| `GET /platform/status` | `items`: API, database, worker, AI model, sandbox (Docker) health |
| `GET /assessments` | Recent assessments (Overview shape: `assessmentType`, `status`, `verdict`) |
| `GET /findings` | Optional `?productId=`. Open findings with proof fields (`description`, `expected`, `actual`, `reproduction`, `runId`): the failed results of each product's latest finished run of each check, worst first (max 50, with `total`). A newer clean run removes them |

## Products

| Method & path | Body | Returns |
|---|---|---|
| `GET /products` | – | `items: Product[]` |
| `GET /products/{id}` | – | `Product` |
| `POST /products/github` | `{ repositoryUrl, name?, environment, riskTier, checks[], ownerEmail }` | `Product` (201) |
| `POST /products/zip` | multipart: `file`, `name`, `environment`, `riskTier`, `checks` (comma separated), `ownerEmail` | `Product` (201) |
| `POST /products/{id}/rediscover` | – | `Product` |
| `POST /products/{id}/assessments` | `{ checks[], ownerEmail }` | `Product` (201) |
| `PUT /products/{id}/target` | `{ url, environment, authorized: true }` | `Product` |
| `DELETE /products/{id}/target` | – | `Product` |
| `POST /products/{id}/sandbox` | – | `Product` (409 if Docker unavailable, source not ready or already building) |
| `DELETE /products/{id}/sandbox` | – | `Product` |
| `GET /products/{id}/sandbox/logs` | – | plain text |
| `GET /agents/{id}` | – | `{ id, name, category, summary, rule, built, runnable, uses_ai, inspired_by, supported_tools, input_schema }`. `runnable`: built and implemented. `input_schema`: JSON schema, or null |
| `POST /agents/{id}/runs` | `{ product_id?, params }` + header `Idempotency-Key` (≤128) | `{ run_id, status: "queued" }` (202), or the same run with `idempotent: true`. 400 planned, 404 unknown, 409 no implementation or disabled, 422 invalid input (`detail: [{ field, message }]`), 429 too many active runs. Testers and admins |
| `GET /agent-runs?agent_id=&product_id=&status=&limit=&offset=` | – | `{ items, total }`, newest first. Each: `id, agent_id, agent_name, product_id, product_name, status, status_detail, summary, error_code, error, created_at, started_at, finished_at, duration_ms` |
| `GET /agent-runs/{id}` | – | the row plus `can_cancel, input, output, provider, model, prompt_tokens, completion_tokens, total_cost_usd, evaluation`. Secrets removed |
| `GET /agent-runs/{id}/tools` | – | `{ items: [{ id, tool_name, arguments, output, status, error, duration_ms, executed_at }] }` |
| `POST /agent-runs/{id}/cancel` | – | `{ status: "cancelled" }`, or the final state with a message if it had already finished. Testers and admins |
| `GET /agents/{id}/config?product_id=` | – | **Admin only.** Saved config or the defaults with `saved: false`: `{ agent_id, product_id, saved, enabled, provider_override, model_override, temperature, max_tokens, timeout_s, parameters, updated_at }` (snake_case). 404 for an unknown agent or product |
| `PUT /agents/{id}/config?product_id=` | `{ enabled, provider_override: "anthropic"\|"openrouter"\|null, model_override (≤150), temperature 0–2\|null, max_tokens 256–8192, timeout_s 10–900, parameters }` | **Admin only.** The saved config plus `status: "ok"`. 422 for a value out of range. Audited (`agent.config`) |
| `GET /products/{id}/sandbox/activity` | – | `{ status, detail, recipe, steps: [{ at, text }], log }`. The live view of a build. Not cached |
| `DELETE /products/{id}` | – | 204 (409 while processing or while a test runs) |

`checks` values: `ui`, `api`, `performance`, `security`, `deployment`. `environment`: `development`, `staging`, `production`. `riskTier`: `tier_1`, `tier_2`, `tier_3`.

### Product

```jsonc
{
  "id": "prd_…", "name": "shop", "productType": "API service",
  "environment": "development", "riskTier": "tier_3",
  "repositoryUrl": "https://github.com/o/r", "sourceType": "github",
  "status": "ready", "statusDetail": null, "registeredAt": "…",
  "discovery": { /* see product-intake.md */ },
  "target": { "url": "…", "environment": "staging", "authorizedAt": "…" } | null,
  "capabilities": [{ "key": "api", "label": "API", "status": "ready", "reason": null }],
  "assessment": {
    "id": "asm_…", "status": "needs-action", "verdict": null, "ownerEmail": "…", "createdAt": "…",
    "checks": [{ "key": "api", "label": "API", "group": "testing", "status": "ready", "reason": null, "runId": null }],
    "steps":  [{ "key": "build", "label": "Build", "status": "done", "detail": "Running" }],
    "next":   { "message": "Running the API check. This page updates by itself.", "tone": "info" },
    "report": { "id": "rep_…", "version": 1, "status": "done", "verdict": "fail", "reasons": ["…"],
                "files": [{ "kind": "html", "label": "Report (HTML)", "bytes": 18234, "sha256": "…" }],
                "pdfError": null, "error": null, "createdAt": "…", "current": true } | null,
    "workflow": [{ "capability": "api", "label": "API", "enabled": true, "options": {}, "runIf": null, "manual": false, "state": "ready", "reason": null }],
    "stopped": false
  } | null,
  "sandbox": { "available": true, "needed": true, "status": "running", "detail": null, "recipe": "python",
               "url": "http://127.0.0.1:55165", "startedAt": "…", "expiresAt": "…" }
}
```

## Product settings

Environment variables for the app (`scope: "app"`) and headers sent with every test request (`scope: "test"`). Values are stored encrypted; secret values are never returned and never written to the audit log.

| Method & path | Body | Returns |
|---|---|---|
| `GET /products/{id}/settings` | – | `ProductSettings` |
| `PUT /products/{id}/settings` | `{ scope, name, value, secret = true }` | `ProductSettings` (422 for a reserved or invalid name, e.g. `PATH`, `PORT`, `Host`, or a multi-line value) |
| `DELETE /products/{id}/settings/{scope}/{name}` | – | `ProductSettings` (404 if missing) |

`ProductSettings`: `{ items: [{ scope, name, secret, value (null if secret), hint ("…0001" if secret) }], suggested: [env var names the code reads, not set yet], restartNeeded: bool }`.

## Test runs

| Method & path | Body | Returns |
|---|---|---|
| `POST /products/{id}/plans` | `{ request }` (5–1000 chars) | `Plan` (201, status `drafting`). 422 without an AI key |
| `GET /products/{id}/plans` | | Latest 10 plans |
| `GET /plans/{id}` | | `Plan` |
| `POST /plans/{id}/run` | `{ approved: bool }` | `Plan`. 409 if the app isn't running, 422 if approval is missing |
| `POST /plans/{id}/cancel` | | `Plan` (stops or discards) |
| `POST /products/{id}/test-runs` | `{ capability: "ui" \| "api" \| "performance" \| "security" \| "deployment", options: {...}, approved: bool }` | `TestRun` (201) |
| `GET /products/{id}/test-runs` | – | latest 50 |
| `GET /test-runs?capability=` | – | latest 100 across products, each with `productName`. Optional one check |
| `GET /test-runs/{id}` | – | `TestRun` + `results[]` |
| `POST /test-runs/{id}/cancel` | – | `TestRun` |
| `GET /test-runs/{id}/artifacts/{name}` | – | file download |

Options: API → see [api-testing.md](api-testing.md); performance → see [performance-testing.md](performance-testing.md); security → see [security-testing.md](security-testing.md#options-api); deployment → see [deployment-readiness.md](deployment-readiness.md#options-api).

`TestRun.status`: `queued`, `running`, `completed`, `error`, `blocked`, `cancelled`. `TestResult.status`: `passed`, `failed`, `error`, `blocked`, `unsupported`, `inconclusive`, `skipped`.

## Verdict and reports

| Method & path | Body | Returns |
|---|---|---|
| `POST /assessments/{id}/finish` | – | `Product`. Cancels running checks, starts nothing more, builds the report. 409 if already finished |
| `POST /assessments/{id}/report` | – | `Product`. Builds a new version. 409 while a report is building or a check runs |
| `PUT /assessments/{id}/workflow` | `{ steps }`. Order, on/off, conditions → `Product`. 422 plain reason, 409 if finished. [workflows.md](workflows.md) |
| `DELETE /assessments/{id}/workflow` | Default workflow → `Product` |
| `GET /assessments/{id}/events` | Server-Sent Events of real execution events; ends when done. [agent-studio.md](agent-studio.md#live-execution) |
| `GET /reports/{id}/html` | – | The HTML report (inline, `Content-Security-Policy` with `sandbox`) |
| `GET /reports/{id}/pdf` | – | The PDF report (404 if it couldn't be printed: see `pdfError`) |

`report.status`: `waiting` (Finish now, a check still stopping), `queued`, `building`, `done`, `failed`. `current` is false once a run starts after the report. Rules: [reports.md](reports.md).

## Settings

Read-only: values come from `backend/.env` ([configuration.md](configuration.md)).

| Method & path | Body | Returns |
|---|---|---|
| `GET /settings/ai` | – | provider, model, `configured`, masked `keyHint`, `verified` (last test) |
| `POST /settings/ai/test` | – | `{ ok, message }` |
| `GET /settings/config` | – | `maxUploadMb`, `maxExtractedMb`, `maxFiles`, `githubTokenSet`, sandbox limits, auto-run settings |

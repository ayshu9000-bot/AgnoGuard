# API testing (Schemathesis)

The API check sends generated requests to every endpoint in the app's OpenAPI spec and reports server crashes, responses that don't match the spec, undocumented status codes and missing validation.

Tool: **Schemathesis 4.33.4** (pinned in `backend/pyproject.toml`). Code: `backend/app/testing/adapters/schemathesis_adapter.py`. UI: `RunApiTestDialog.tsx`, `TestRunPage.tsx`.

## Where requests go

To the **live URL** if one is set and authorised, otherwise to the **running sandbox** (`http://127.0.0.1:<port>`). No target → the check is blocked. Production → read-only only, started by hand (never automatically); write requests are refused, even approved.

## Finding the spec

In this order; the first that works is used:

1. A spec path or URL given in the options (URL must be on the target's host).
2. The running app's own spec when discovery saw FastAPI (`/openapi.json`).
3. The first spec file found in the repository.
4. Probing the app: `/openapi.json`, `/swagger.json`, `/v3/api-docs`, `/api/openapi.json`, `/docs/openapi.json`.

No spec → the run ends **blocked** with an "unsupported" result. It is never reported as passed. Nothing is sent to the app, so all numbers on the run page are empty and the duration is 0 s. The run page explains this under the warning (and hides the "state-changing requests approved" line, since no requests were sent).

### What is an OpenAPI spec?

A file (`openapi.json` / `openapi.yaml`, also called Swagger) that lists every endpoint of an API: its path, method, inputs and the responses it returns. Schemathesis reads it to know what to call and what a correct answer looks like. Without it there's nothing to generate tests from.

| App | Has a spec? |
|---|---|
| FastAPI | Yes, automatically at `/openapi.json` |
| NestJS, Spring Boot, ASP.NET | Usually, if Swagger is enabled |
| Express, Flask, Django, plain PHP, static sites | No, unless the developers added one |

To enable API testing for an app without one: add an `openapi.yaml` to the repo (AgnoGuard finds it automatically), or have the app serve one at `/openapi.json`. Performance testing doesn't need a spec.

## Options (Run dialog)

| Option | Default | Limits |
|---|---|---|
| Depth (`maxSeconds`) | 120 s (Quick 30 · Standard 120 · Deep 300) | 10–900 s |
| Skip paths (`excludePaths`) | none | regex, max 20 |
| Include POST/PUT/PATCH/DELETE (`allowStateChanging`) | off | needs the approval tick; refused (422) without it |
| `maxExamples` | 25 per operation | 1–200 |
| `ratePerSecond` | 20 | 1–100 |
| `requestTimeout` | 10 s | 1–60 |
| `seed` | random, recorded in the summary | – |

## How it runs

Fixed argument list, no shell, minimal environment, in a temporary folder:
`schemathesis run <spec> --checks all --max-examples N --max-time S --workers 1 --request-timeout T --rate-limit R/s --max-redirects 0 --report json,junit,ndjson --output-sanitize true --generation-database none --seed X` plus `--include-method GET/HEAD/OPTIONS` unless state-changing requests are approved.

`PYTHONIOENCODING=utf-8` is set: without it Schemathesis crashes on Windows ("unknown encoding: utf-8:surrogateescape").

## Results

Each operation becomes one result per finding:

| Field | From |
|---|---|
| name | `GET /items/{item_id} · Server error + Undocumented status code` |
| status | `failed` / `passed` / `error` / `skipped` |
| severity | Schemathesis' severity (critical/high/medium/low) |
| expected, actual | Parsed from the failure (e.g. `Received: 500`) |
| reproduction | A `curl` command |

Summary: operations tested/total, test cases generated, unique failures, passed/failed/errors, seed, spec used, methods.

Evidence (redacted, with SHA-256): JSON report, JUnit XML, NDJSON request/response events, tool log.

## Verified

Against the deliberately buggy test API (`backend/tests/targets/buggy_api.py`) running in a real Docker sandbox: 526 requests over 4 operations, found the 500 crash on `GET /items/{item_id}` (critical) and the schema violation on `GET /users/{user_id}` (high).

## Linked calls

After Schemathesis, the API Action Agent (`backend/app/testing/adapters/api_chain.py`) follows links in the spec: `GET /x` then `GET /x/{id}` with a real id from the list. Failed: item not found, or the item has another id. Skipped: empty list. GET only, no body, at most 10 pairs. Fixed code, no AI. Turn off with option `chainCalls: false`. Results appear with the other API results; the summary adds `chainsTotal` and `chainsFailed`. 7 tests (`tests/test_api_chain.py`). Not built: create then delete chains (will need approval).


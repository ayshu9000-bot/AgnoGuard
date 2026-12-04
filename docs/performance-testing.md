# Performance testing (Locust)

The performance check puts controlled load on the app and measures response times, throughput and errors per endpoint, against thresholds.

Tool: **Locust 2.47.0** (pinned in `backend/pyproject.toml`). Code: `backend/app/testing/adapters/locust_adapter.py`, `locustfile_template.py`. UI: `RunPerformanceTestDialog.tsx`, `TestRunPage.tsx`.

## Where load goes

To the authorised live URL, otherwise the running sandbox. Production is refused before a run is created (load tests never run on production, even approved).

## The locustfile

AgnoGuard always uses **its own** script (`locustfile_template.py`). A `locustfile.py` in the product's repository is never run: it is code, and code from the product only runs in the sandbox.

The script:
- sends **GET requests only**, no redirects, with a per-request timeout;
- picks endpoints at random (weighted) from the list it is given;
- paces each simulated user with `constant_throughput(ratePerUser)`, which caps total load;
- counts only **5xx responses, timeouts and connection errors** as failures. 4xx answers (for example 404 for a sample id) are normal API behaviour;
- runs a watcher that **stops the test early** if more than 50% of requests fail after at least 20 requests (app overloaded or down).

## Which endpoints

1. Paths given in the dialog (comma separated, must start with `/`), or else
2. GET operations from the app's OpenAPI spec (running app first, then repo files). Path parameters get the sample value `1`. Plain paths come before templated ones. Max 20. Or else
3. The home page `/`.

The summary records which source was used (`endpointSource`).

## Load settings and limits

| Setting | Default | Hard limit | Needs approval above |
|---|---|---|---|
| Users | 10 | 50 | 20 |
| Duration | 60 s | 15–300 s | 120 s |
| Ramp-up (users/s) | 2 | 0.5–10 | – |
| Requests per user per second | 1 | 0.1–5 | – |
| Total requests per second (users × rate) | 10 | 100 | 25 |
| Request timeout | 10 s | 1–60 s | – |

The backend enforces these (`PerformanceOptions`); the dialog only offers presets inside them:

| Preset | Users | Duration | Approval |
|---|---|---|---|
| Light | 5 | 30 s | no |
| Normal | 10 | 1 min | no |
| Heavy | 30 | 2 min | yes |
| Peak | 50 | 5 min | yes |

Without approval, high load is refused with 422 "Approval required for high load." Above a hard limit: "Too much load". Locust stops itself at the duration; AgnoGuard also kills the process at duration + 60 s.

## Thresholds and results

| Result | Passes when | Severity if not |
|---|---|---|
| Response time (p95) | p95 of all requests ≤ threshold (default 1000 ms; dialog: 300 ms–5 s) | medium |
| Error rate | failed requests ≤ 1% | high |
| One per endpoint | its p95 and error rate are within the thresholds | medium (slow) / high (errors) |
| One per distinct failure | – (always failed) | high |
| Safety stop | – (only present when the test stopped early) | high |

Zero requests completed → the run ends as **error** ("No requests completed"), never as passed.

Summary: requests, req/s, p95, error rate, users, duration, endpoints and their source. Metrics: totals and per endpoint (requests, req/s, average, p50, p95, p99, max, errors).

Evidence: stats CSV, failures CSV, stats over time CSV, load settings JSON, tool log (all redacted, with SHA-256).

## Verified

- Unit tests: limits, approval thresholds, spec endpoint selection, stats parsing, safety-stop reporting.
- Real Locust runs against a controlled app (`tests/targets/perf_api.py`): a 400 ms endpoint is flagged slow against a 300 ms threshold, a fast one passes; an always-failing endpoint triggers the safety stop well before the time limit.
- Live: the buggy shop API in a real Docker sandbox, 10 users for 30 s → 280 requests, 9.6 req/s, p95 33 ms, 0% errors, 4 endpoints taken from the spec.

# Verdict and report

When an assessment's checks have finished, AgnoGuard decides a verdict with fixed rules and builds a report in HTML and PDF. **No AI is involved in the verdict.**

Code: `backend/app/policy.py` (rules), `backend/app/reports.py` (when to build, HTML, PDF), `backend/app/api/reports.py`, `frontend/src/features/products/ReportPanel.tsx`.

## Verdict

| Verdict | When |
|---|---|
| **FAIL** | Any check failed: it has a failed result at or above the fail level (default **high**) |
| **INCONCLUSIVE** | No check failed, but at least one is incomplete or not tested, or no check applied |
| **PASS** | Every check that applies passed |

Per check:

| Result | When |
|---|---|
| Failed | A failed result at or above the fail level. A failed result **without a severity counts as high**. Counts even if the run later broke |
| Incomplete | The run ended with an error, was blocked or cancelled; or has `error`, `blocked` or `inconclusive` results; or has no passed or failed results |
| Not tested | Never ran (blocked, no sandbox, Finish now before it started). When the app's build failed, the reason says so: "The app couldn't be built: …" |
| Not applicable | The check doesn't apply (e.g. UI for an API-only app). Listed; **never counts as passed** |
| Passed | Completed, has results, none of the above |

- Failed results **below** the fail level (e.g. medium) are listed as findings but don't fail the verdict.
- `skipped` and `unsupported` parts of a run (e.g. AI journeys without an AI key) are listed under **Not covered** and don't block a pass.
- Fail level: `AGNOGUARD_POLICY_FAIL_SEVERITY` (`critical`, `high`, `medium`, `low`).

## When a report is built

On the job queue, automatically, when the latest assessment **settles**:

| Situation | Report? |
|---|---|
| Every check done, errored, cancelled or skipped | Yes |
| App build failed (checks that need the app are blocked) | Yes: only a code change helps |
| A check still ready to run, or waiting for the sandbox | No |
| Blocked for something you can fix (Docker not running, sandbox not started) | No: fix it, or click **Finish now** |
| Same results as the last report | No new report |
| A run finished after the last report | New version |

- **Finish now** (Assessment card): cancels running checks, starts nothing more, and builds the report. Checks that didn't run are *not tested*, so the verdict can't be PASS. If a check is still stopping, the report waits for it.
- **Rebuild** (report row): builds a new version from the current results.
- Starting a run clears the verdict until the next report.
- Every version is kept: `data/reports/<assessment id>/report-v<n>.html|pdf`. Deleted with the product.

## What the report contains

1. Product, source, assessment id, report version and time.
2. Verdict and the reasons (from the rules).
3. Each check: result, why, tool and version, duration, target, result counts, key numbers from the run.
4. Findings by severity: name, check, rule code, description, expected/actual, how to reproduce. Up to 300 in detail.
5. Not covered: parts that were skipped, unsupported, inconclusive, blocked or errored.
6. Evidence: every stored file of every run, with size and **SHA-256**.
7. The policy rules and fail level.

The HTML and PDF files' own SHA-256 is shown on hover over the **HTML** / **PDF** links and returned by the API.

## Safety

| Rule | How |
|---|---|
| The verdict is never AI | `policy.py` only; AI explanations and plans can't change a result |
| Nothing unfinished passes | See the rules above; unknown severities count as high |
| No secrets | Results were redacted when stored; the finished HTML is redacted again (patterns + the product's secret values and test-login values) |
| App text can't run | Everything is HTML-escaped. The page has its own CSP (`default-src 'none'`), and the API serves it with a CSP including `sandbox` (no scripts, forms, network or framing) and `nosniff` |
| PDF printing is contained | Chromium in the browser image (`agnoguard/ui-browser:1.49.1`), `--network none`, JavaScript off, every request aborted, all capabilities dropped, non-root, 1 GB / 1 CPU / 512 processes, removed after. The HTML goes in on stdin; no folders are shared |
| Tamper-evident | Every file listed with SHA-256 |

Without Docker the HTML report is still built; the card says why there is no PDF.

## Time limits

Each tool has its own limits (API `maxSeconds`, performance duration + 60 s, UI journey time, scanner timeouts). As a backstop, a run still going after `AGNOGUARD_CHECK_TIMEOUT_MINUTES` (90) is told to stop; it ends **cancelled**, never passed. Checked every 30 s.

## API

| Call | Purpose |
|---|---|
| `POST /assessments/{id}/finish` | Finish now. 409 if already finished |
| `POST /assessments/{id}/report` | Rebuild. 409 while a report is building or a check runs |
| `GET /reports/{id}/html`, `GET /reports/{id}/pdf` | The files (inline) |
| `GET /products/{id}` | `assessment.report` (latest: status, verdict, reasons, files with SHA-256, `current`) and `assessment.stopped` |

Viewers can open reports but not finish or rebuild.

## Verified

- 15 tests (`tests/test_reports.py`): every policy rule; a failed build named as the reason; HTML escaping; the printer's lockdown flags; a real Schemathesis run against a buggy API giving **FAIL** with every evidence hash in the report; no duplicate report for the same results; a new version after a new run; Finish now giving **INCONCLUSIVE** with "not tested"; Finish now during a run; the time-limit backstop; a real PDF from the browser container.

## Not yet

- Email to the owner (Phase 12).
- Screenshots inside the report (they're linked from the run pages).
- Old report versions aren't listed in the UI (they're kept on disk and in the database).

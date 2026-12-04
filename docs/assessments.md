# Assessments

An assessment records what the owner asked to check and who receives the report. Each product shows its latest assessment; "New" on the Assessment card starts another one (earlier ones stay in the Overview list).

Code: `backend/app/assessments.py`, `frontend/src/features/products/AssessmentCard.tsx`, `ChecksPicker.tsx`.

## Types

The user picks one type. The type maps to checks:

| Type (UI) | Checks created |
|---|---|
| Full assessment | UI, API, Performance, Security, Deployment |
| Testing | UI, API, Performance |
| Security | Security |
| Deployment readiness | Deployment (built, [deployment-readiness.md](deployment-readiness.md)) |

The API itself takes the list of checks (`"checks": ["ui","api","performance"]`), so the mapping lives in the frontend (`KIND_CHECKS`). The Overview labels an assessment by its checks: one group → that group's name, several → "Full assessment".

## Checks today

| Check | Tool | Built? | Needs a running app |
|---|---|---|---|
| UI | Playwright 1.49.1 page crawl + AI journeys ([ui-testing.md](ui-testing.md)) | Yes | Yes |
| API | Schemathesis 4.33.4 | Yes | Yes |
| Performance | Locust 2.47.0 | Yes | Yes |
| Security | Semgrep, Gitleaks, OSV-Scanner, Trivy, ZAP (optional) | Built ([security-testing.md](security-testing.md)). Ready once the source is ready; needs no app | Source only (running-app scan needs one) |
| Deployment (built, [deployment-readiness.md](deployment-readiness.md)) | Build, start, health, Hadolint | Planned (Phase 9) | Yes |

## How a check's state is decided

States are computed from real data every time the product is read. Nothing is cached, nothing is assumed.

```mermaid
flowchart TD
  S{"Product ready?"} -- "no, still processing" --> W["Waiting"]
  S -- "failed" --> B1["Blocked · Source failed"]
  S -- "yes" --> L{"Applies to this app?<br/>(library, no web UI…)"}
  L -- no --> SK["Skipped"]
  L -- yes --> T{"Tool built?"}
  T -- no --> B2["Blocked · Not available yet"]
  T -- yes --> R{"Has a run in this assessment?"}
  R -- yes --> RS["Running / Done / Error / Cancelled<br/>(from the latest run)"]
  R -- no --> P{"Target?"}
  P -- "live URL on production" --> B3["Ready · read-only, start by hand<br/>(Performance: Blocked)"]
  P -- "live URL or sandbox running" --> RD["Ready"]
  P -- "sandbox building" --> W2["Waiting · Waiting for sandbox"]
  P -- none --> B4["Blocked · Needs sandbox or live URL"]
```

Skip rules:

| App type | UI | API | Performance | Deployment (built, [deployment-readiness.md](deployment-readiness.md)) | Reason shown |
|---|---|---|---|---|---|
| `desktop` | skipped | skipped | skipped | skipped | "Desktop app · no web server" |
| `library` | skipped | skipped | skipped | skipped | "No web server" |
| `backend-api` | skipped | – | – | – | "No web UI" |

## Overall status

| Status | When |
|---|---|
| `preparing` | Source still being fetched or analysed |
| `running` | Any check is running |
| `complete` | Every check is done, errored, cancelled or skipped, or the assessment was ended with **Finish now** |
| `needs-action` | Anything else (something is ready to run, or blocked) |

`verdict` (`pass`, `fail`, `inconclusive`) is set by the policy engine when a report is built, and cleared when a new run starts. Fixed rules only; blocked, skipped or errored checks never count as a pass. `report` is the latest report and `stopped` is true after **Finish now**. See [reports.md](reports.md).

## Progress steps

The card shows six steps: **Fetch → Analyse → Build → Run checks → Report → Email**.

| Step | done | active | failed / blocked | skipped |
|---|---|---|---|---|
| Fetch | source extracted | downloading/extracting | failed with the reason | – |
| Analyse | discovery finished | analysing | failed | – |
| Build | sandbox running | building/starting | build failed; blocked when Docker isn't available | live URL used; "Not needed" when every check that needs a running app is skipped |
| Run checks | all checks finished or skipped; "Finished early" after Finish now | a check is running | blocked when nothing can run | "Nothing applies" when every check is skipped |
| Report | the verdict (PASS / FAIL / INCONCLUSIVE) | "Building" | "Couldn't build" | – (pending: "After the checks", or "Out of date" while a new run goes) |
| Email | – | – | pending · "Not available yet" | – |

## Automatic runs

`testing.service.autorun()` starts the next check of the latest assessment when the app can be reached. It is called when the sandbox becomes running, when a live URL is saved, when a new assessment starts, and after every finished run.

| Rule | Why |
|---|---|
| Order: API, UI, Performance, Deployment, Security | Load tests shouldn't disturb API tests; the source scan needs no app, so it never delays them |
| One run at a time per product | Same |
| Default options only: API read-only, max 2 min; performance 10 users, 1 min | Choosing the assessment type is consent for safe checks, not for state changes or heavy load |
| Never anything that needs approval | Approvals are given by a person, in the Run dialog |
| Each check once per assessment | "Run again" is manual |
| Off with `AGNOGUARD_AUTO_RUN_CHECKS=false` | Tests and debugging |
| Nothing after **Finish now** | The person ended it |
| Any run over `AGNOGUARD_CHECK_TIMEOUT_MINUTES` (90) is stopped | A stuck tool can't hold the assessment forever |

Each automatic start is audited as `testing.run.auto`. When nothing more starts and every check has ended, the report is built ([reports.md](reports.md#when-a-report-is-built)).

## Next-step message

`assessment.next` is one sentence with a tone (`info`, `success`, `warning`, `danger`) that says what is happening or what the user should do. See the full list in [workflow.md](workflow.md#the-message-line).

## Runs and assessments

A test run started from the product page is attached to the latest assessment if that assessment includes the check. Runs keep their `assessmentId`, so a later report can collect exactly that assessment's evidence.

## API

| Call | Purpose |
|---|---|
| `POST /products/github`, `POST /products/zip` | Register a product **and** its first assessment (`checks`, `ownerEmail` required) |
| `POST /products/{id}/assessments` | Start a new assessment for an existing product |
| `GET /products/{id}` | Includes `assessment` (latest, with `checks` and `steps`) |
| `GET /assessments` | Recent assessments for the Overview |

The owner email is validated (`name@domain.tld`, max 254 characters) and stored lower-case. Nothing is sent to it yet.

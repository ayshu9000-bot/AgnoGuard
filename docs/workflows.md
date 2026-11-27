# Workflows

A workflow sets the order of an assessment's checks, which are on, and simple conditions. The orchestrator follows it. The verdict is still fixed rules ([reports.md](reports.md)).

Code: `backend/app/workflows.py`. Edited in Agent Studio → **Workflow** (a flow canvas) ([agent-studio.md](agent-studio.md)). Stored on the assessment (`assessments.workflow`); empty means the default.

## A step

```json
{ "capability": "performance", "enabled": true, "options": {}, "runIf": { "after": "api", "result": "passed" } }
```

| Field | Meaning |
|---|---|
| `capability` | `ui`, `api`, `performance`, `security` or `deployment`. One step per check of the assessment |
| `enabled` | Off: skipped, shown as "Turned off" |
| `options` | Only what you change. The `.env` defaults fill the rest. Same models and hard limits as a manual run |
| `runIf` | `after`: a check above it, and on. `result`: `passed`, or `not-passed` (failed, incomplete, errored or cancelled) |

No other fields. No commands, no code. Unknown fields are refused.

## Layouts

Buttons above the steps in the Workflow tab fill the canvas with a ready-made layout. Nothing is saved until you press Save.

| Layout | Result |
|---|---|
| Standard | Default order, all on, no conditions |
| Quick | API and Security on; the rest off |
| Security first | Security on top, then the default order |
| Stop early | Each check runs only if the one before it passed |

Checks that already ran stay on. Step options are kept. Code: `frontend/src/features/agent-studio/pipeline.ts` (`applyPreset`, 3 tests).

## Rules

- Default order: API, UI, Performance, Deployment, Security.
- Waiting: a condition on a check that hasn't finished waits.
- Skipping: condition not met, or off. Shown as Skipped with the reason; the report lists it as Not applicable. It is never a pass.
- A check that already ran can't be turned off.
- A step that needs approval (state-changing requests, form submits, load above 20 users) never starts by itself. It stays Ready until you run it with the approval tick. The assessment's report waits, or use **Finish now**.
- A finished assessment can't be changed. Viewers can't change anything.
- Every change is audited (`assessment.workflow`).

## API

| Call | Purpose |
|---|---|
| `PUT /assessments/{id}/workflow` | `{ steps: [...] }`. 422 with a plain reason if invalid. 409 if finished |
| `DELETE /assessments/{id}/workflow` | Back to the default |
| `GET /products/{id}` → `assessment.workflow` | Each step with `label`, `manual`, `state`, `reason` |

## Verified

- 23 tests (`tests/test_workflows.py`): every refusal; conditions waiting, skipping and going from real results; the API; and a real run where API fails, Performance (only if API passed) is skipped, and the report comes: FAIL.
- 6 frontend tests for the editor's rules.

## Not yet

- A canvas editor (Agent Studio's Workflow Builder is a draft tool and doesn't run).
- Workflows shared between products (each assessment has its own).
- Approval and Email steps (Email arrives with Phase 12).

# Frontend audit

Date: 2026-11-23. Method: read every page, component and the data layer in `frontend/src`; ran typecheck, tests and a production build; compared each screen with the backend routes in `backend/app/api`. **Not done:** I did not open the app in a browser (no browser tool in this session), so layout, dark mode and mobile are unchecked.

## Summary

- 15 sidebar items. **5 work** (Overview, Products, Agent Studio, Users, Settings). **10 are "Coming soon" pages** with no data.
- Two more screens work but are not in the sidebar: a product page and a test-run page.
- So 7 real screens. Most of the product's value (runs, results, reports, plans) lives on the product page.
- Typecheck is clean (`strict`, no unused code flagged). 21 tests pass. Production build works: main bundle 474 KB (142 KB gzip), Agent Studio 313 KB (95 KB gzip, loaded only when opened).
- No linter, no component tests, no browser (end-to-end) tests.

## Pages

| Route | Status | Notes |
|---|---|---|
| `/` Overview | Works, partly empty | Findings tiles are always 0 (see A1). "New assessment" is always disabled (A2) |
| `/products` | Works | Header says "UI · API · Perf" but 5 badges show (B1) |
| `/products/:id` | Works, the main screen | Plan, assessment, runs, stack, sandbox, settings, live URL, report |
| `/runs/:id` | Works | Stats, endpoints, results, evidence download |
| `/agent-studio` | Works | Agents, Pipeline, Builder (draft), Live |
| `/admin/users` | Works | Add, role, turn off, new password, delete |
| `/settings` | Works, read-only | Shows `.env` values; no editing by design |
| `/assessments`, `/agents`, `/integrations`, `/testing`, `/security`, `/deployment`, `/monitoring`, `/reports`, `/admin/policies`, `/admin/audit` | Placeholder | One shared "Not yet available" page |

## A. Wrong or misleading (fix first)

1. **Open findings is always 0.** Backend `GET /findings` returns a fixed empty list (`backend/app/api/platform.py`). So Overview "Open findings", "No critical findings", Product health "open findings" and "Open findings" card are always empty, even when a security scan found issues. This looks like good news and is not.
2. **"New assessment" on Overview is permanently disabled** (`OverviewPage.tsx`: `ASSESSMENTS_AVAILABLE = false`, tooltip "Coming with Testing"). Assessments are created on a product page. The dialog behind it, `useCreateAssessment` and `assessmentService.create` are dead: the backend has no `POST /assessments`. The dialog also talks about a "Planning Agent" proposing a plan, which is not how the product works now.
3. **"Report goes to {email}" and "The report is sent here."** (`AssessmentCard.tsx`, `AddProductDialog.tsx`). Email is Phase 12 and is not built. Nothing is sent.
4. **Top bar "API connected" is a guess.** It is green whenever `VITE_API_BASE_URL` is set, even if the backend is down. The real health check (`/platform/status`) exists and is already used on Overview.
5. **Top bar product selector only scopes Overview.** Pick a product and no other page changes. It looks global.
6. **Notifications bell is always empty** ("feed not connected"). There is no notifications backend.
7. **Sidebar "Agent Registry" is a placeholder, but the Agents list exists** in Agent Studio → Agents. Two names for one thing, one of them empty.
8. **Builder and Pipeline overlap.** Builder is a draft that runs nothing; Pipeline is the real workflow. You said the old builder was hard to understand; the two tabs still compete.

## B. Small details

1. Products table header "UI · API · Perf" vs 5 badges (UI, API, Performance, Deployment, Security) from the backend.
2. API test dialog: "Skip paths" splits on commas, so a regex like `^/a{1,3}` breaks. No switch for the new linked-calls option (`chainCalls`).
3. "Finish now" uses the browser `window.confirm`; every other confirmation uses the app's own dialog.
4. Tab title never changes: it is "AgnoGuard · Engineering Command Center" on every page.
5. Builder "Start from…" replaces the canvas with no warning if you have unsaved changes.
6. Live tab wording is developer language: "Execution source", "execution.started event", "Disconnect". No-backend text points at `docs/api-contract.md`.
7. Overview no-backend notice tells the user to edit `frontend/.env`. Wrong audience for a signed-in user.
8. `endpoints.ts`, `types/domain.ts` and `events.ts` still say "PROPOSED contract… no backend available". The backend exists. `endpoints.workflow` and `endpoints.assessment` are unused.
9. Sample data and the run simulation (`data/sample.ts`, `live/simulation.ts`) stay in the source. They are dev-only and switched off, but they are extra code to maintain.
10. Sidebar collapses to icons under 1024 px with no menu button for phones. Tables scroll sideways.
11. A signed-out session (401) shows the sign-in screen and drops anything unsaved, such as a Pipeline draft.
12. Several nav entries carry `planned: [...]` text for pages that are `ready` (Products, Settings). Unused.

## C. Placeholders the backend could already feed

| Page | What exists in the backend | Missing |
|---|---|---|
| Testing | Test runs and results per product | A list across products |
| Reports | Reports with HTML/PDF per assessment | A list across assessments |
| Security | Security results in runs | Real `/findings` (A1) |
| Deployment | Deployment check runs | List view |
| Audit Logs | `audit.py` writes events | No API route |
| Policies | `policy.py` rules | No API route |
| Assessments | `GET /assessments` (50 latest) | A page that uses it |
| Integrations, Monitoring | Nothing | Everything |

## D. Quality

- **Good:** consistent loading, error and empty states (`QueryState`); 401 handling; skip-to-content link; labelled controls; Radix dialogs and popovers; tool output shown as plain text, never HTML; role-based hiding of edit buttons with the backend enforcing it; clean typecheck.
- **Missing:** no lint; tests cover only the pipeline, builder and live-event logic (no page, form or dialog tests); no browser tests; no per-page titles.
- **Unresolved:** the earlier report "Cannot read properties of undefined (reading 'map')" on Agent Studio. I could not reproduce it from the code: a 401 becomes an error state, not undefined data. Still needs the browser console stack trace.

## E. Fixed during this audit

- API test summary counts (Failed, Passed, Errors) ignored the linked-call results, so the header could disagree with the results list. Counts are now recomputed over all results (`schemathesis_adapter.py`, 1 new test).

## Suggested order

1. A1: make `/findings` real from stored results, or hide the finding tiles until it is.
2. A2, A3, A4: remove or correct the three misleading claims (dead button, email, connection dot).
3. A5: either make the product selector global or label it "Overview only".
4. B1, B2, B3: quick fixes.
5. Remove the "Agent Registry" placeholder and point it at Agent Studio → Agents (A7).
6. Decide Builder vs Pipeline (A8).
7. Then build the placeholders in C, starting with Reports and Testing.

## Status after the first fix pass (2026-11-23)

Done:
- A1: `/findings` is real. Overview tiles, Product health and a new Security page use it.
- A2: dead "New assessment" button, dialog and API call removed. Overview has "Add product".
- A3: email claims removed.
- A4: top-bar dot is real (Online, Issue, Offline).
- A5: the product selector now filters Overview, Testing, Security, Deployment and Reports.
- A6: notifications bell removed.
- A7: sidebar lists only working pages. Placeholders removed. New pages: Testing, Security, Deployment, Reports.
- B1, B2, B3, B4: header, skip paths (one per line) and a "Follow links" option, own confirm dialog, page titles.
- B6, B7, B8, B12: wording, stale comments and unused code.
- Descriptions removed from Overview cards, empty states and the Live tab.

Done later: A8 and B5. Builder and Pipeline became one Workflow canvas. Still open: B9 (sample data code), B10 (no phone menu), B11 (session end drops drafts), no linter, no page tests, no browser test, the Agent Studio "reading 'map'" crash.
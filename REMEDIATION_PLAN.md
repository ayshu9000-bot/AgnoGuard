# AgnoGuard technical remediation plan

**Prepared:** 4 December 2026  
**Inputs:** current repository working tree, `AUDIT_BLUEPRINT_GAP_ANALYSIS.md`, and the user's technical remediation prompt.  
**State:** inspection and planning complete; implementation proceeds in the phases below. The plan does not treat recommendations inside the blueprint as a request to rebuild the product.

## 1. Architecture and dependency map

```text
React/Vite UI
  ├─ api/client.ts, services.ts, queries.ts
  ├─ auth, products, testing, agent-studio, autonomous assessment, reports, deployment views
  └─ reads backend state; some agent-studio preview/simulation components are explicitly local UI behavior
             │ HTTP / SSE (/api/v1)
             ▼
FastAPI app.main lifespan + api router
  ├─ auth/security dependencies ─ session cookie ─ users / sessions
  ├─ products ─ ZIP/GitHub intake ─ extraction/workspace ─ discovery/preflight
  ├─ testing ─ capability adapters ─ TestRun/TestResult + local evidence artifacts
  ├─ jobs ─ DB-backed queue/thread pool ─ intake/build/check/agent handlers
  ├─ orchestration ─ LangGraph state, checkpoints, approvals, assessment events
  ├─ agent_platform ─ agent registry/runtime ─ model provider + bounded tool executor
  ├─ governance ─ scoring + release policy + Release Passport
  ├─ deployments ─ plan/approval/execution/strategy/rollback APIs
  └─ reports, audit, settings, platform/readiness, assistant and administration APIs
             │
             ├─ SQLAlchemy models ─ SQLite local / PostgreSQL configured ─ Alembic migrations
             ├─ workspace/data directories ─ source, sandboxes, local evidence and reports
             ├─ Docker ─ isolated build/scanner/browser/service containers and sidecars
             └─ external model, GitHub, MobSF, Android SDK/Maestro integrations (configuration-dependent)
```

### Important current boundaries

- The UI and API have a broad contract surface (about 109 route decorators found); backend route and object-level authorization need systematic coverage.
- Product intake is separate from build/test execution: intake/download and source workspaces feed persisted products; the DB-backed job runner dispatches long work; testing adapters persist runs/results and put artifacts under local evidence storage.
- There are **two governance outputs with different scopes**. The assessment workflow's `backend/app/orchestration/nodes.py` calls `backend/app/policy.py` for its assessment/report verdict; Release Passport evaluation is implemented in `backend/app/governance/policy_engine.py` for release eligibility. Keep those outputs distinct and make the release evaluator the sole authority for Passport eligibility; a passing assessment report alone must never imply release eligibility.
- There are also two asynchronous systems: the custom DB-backed `jobs.py` runner and LangGraph workflow execution/checkpointing. A change must preserve which state machine owns a given lifecycle; don't replace either until recovery/cancellation semantics are tested.
- The deployment API currently uses strategy objects that manufacture result records. This is distinct from Docker sandbox execution, which is an actual execution path. A successful sandbox build is not evidence that a deployment occurred.
- Backend CI is configured, but no tracked `backend/tests` suite exists in this tree. Existing checked-in tests are frontend Vitest tests.

## 2. Baseline and change protection

At planning time, the working tree has **72 pre-existing modified or untracked paths** (including backend configuration, intake/discovery, sandbox, testing, agent/orchestration code, frontend screens, and the earlier audit report). These changes are not part of this remediation plan and will be preserved. Do not reset, clean, stage, or overwrite them. Before touching an already modified file, inspect its diff and make the smallest edit against its current contents. The current audit report and this plan are intentional new deliverables.

No tests/builds or live workflows had been run at the end of the planning pass. During implementation, the backend suite was added and run as recorded below; no live deployment or external integration workflow was run.

### Implementation progress (4 December 2026)

- **Phase 1 core complete:** release policy now requires planned mandatory checks, non-empty audited evidence with matching provenance, real execution, complete release bindings, and a ready/healthy runtime target when required. Missing/skipped/blocked checks are inconclusive, failures block, and an empty QA result no longer scores 100. Evidence audit reports missing and empty artifact sets as errors. Assessment/report verdict remains a separate output.
- **Phase 2 core complete, provenance integration pending:** Passport signing now requires a configured base64 key ring and active key ID; there is no public or file-based fallback. Key IDs are signed, rotation can retain previous keys for verification, legacy unversioned passports fail verification, and successful/failed API issuance/verification is audited. New passes require policy version and release identity fields. Real source/artifact digests are not yet produced by intake/build, so current releases correctly remain inconclusive until Phase 6.
- **Phase 3 partial:** ZIP and GitHub product creation explicitly assigns the authenticated user's organization. Broader account membership, project authorization, and route-by-route object scope coverage remain open.
- **Phase 4 immediate safety guard complete:** deployment and rollback API execution return HTTP 503 until a real provider and persisted, independent approval workflow exist. Planning/approval UI/API contracts still need clear unavailable labeling and provider-backed implementation.
- **Phase 5 partial:** routine variable discovery skips filenames matching configured sensitive-file patterns without opening them (except explicitly ignored safe templates). File-specific backend consent records and narrow approved reads remain open.
- **Phases 6–7 open:** immutable source/build digests, CI/UI reconciliation, migration and authorization tests, and a real supported web/API vertical slice remain open.
- **Verification:** `backend\\.venv\\Scripts\\python.exe -m pytest tests -q -p no:cacheprovider` — **21 passed**. `git diff --check` passed; Git emitted line-ending normalization warnings for already modified CRLF files. No frontend build, CI run, live service, Docker workflow, or deployment exercise was run.

## 3. Prioritized implementation phases

### Phase 1 — Establish test harness and fail-closed governance

**Why first:** Release policy must be trustworthy before a passport or deployment can rely on it. Add the absent backend test package and fixtures first. Test both the active assessment policy (`app.policy`) and governance evaluator to expose behavior and prevent parallel policy drift. Consolidate to a single authoritative decision contract without deleting the legacy API shape prematurely.

**Work:**

1. Map existing state/result/evidence models and both evaluators; document current consumers and frontend verdict fields.
2. Add backend unit tests for empty/incomplete assessments, required checks, every terminal state, missing/invalid evidence, unhealthy/not-ready target, and policy exceptions.
3. Add a versioned, typed policy configuration with an explicit set of mandatory checks and safe default. Do not infer mandatory coverage from whatever happened to run.
4. Make missing policy/audit/evidence, missing mandatory checks, skipped mandatory checks, blocked/failed execution, and incomplete workflow resolve to blocked or inconclusive; only all required successful checks with integrity-verified evidence can be eligible.
5. Enforce sandbox/target readiness and bind the policy version and reasons to the persisted assessment decision/Passport input.
6. Update API/UI decision mapping only as needed to preserve distinct blocked, inconclusive, and failed states.

**Exit checks:** focused backend governance tests pass; both policy entry points yield the same answer for shared cases; no empty assessment can pass; no AI output can affect the result.

### Phase 2 — Passport signing, verification, and provenance contract

**Work:**

1. Inspect existing secret/config conventions and any existing key material lifecycle. Add a validated active key ID and verification key ring, supplied only through secure configuration/secret references; do not invent or silently generate a signing secret.
2. Missing signing key must prevent issuance; missing/untrusted verification key must reject verification. Use the established `cryptography` package and constant-time signature comparison.
3. Add key ID and schema/version to Passport; support verification with prior keys during rotation while new passports use only the active key.
4. Bind signed data to organization/project, product, source snapshot or commit, assessment, artifact digest, decision and policy version. Missing identity/digest fields must prevent an eligible release.
5. Persist and audit signing/verification outcomes without logging secret material.

**Exit checks:** valid/modified/wrong/missing-key/rotated-key and artifact-mismatch tests pass; existing Passport reads have an explicit compatibility/migration path; sample configuration documents required secret setup.

### Phase 3 — Tenant model and authorization enforcement

**Work:**

1. Inventory every tenant-owned table and route, including background job payloads, reports, evidence, approvals and agent-run resources.
2. Define a consistent Organization and membership relationship using existing organization/model code where possible; remove shared implicit `org_default` behavior for customer-created objects.
3. Add a migration that safely backfills existing local records/users into an explicit legacy organization and preserves IDs/data.
4. Thread authenticated organization context into product creation, assessments, jobs, evidence, reports and deployment records.
5. Apply scoped reads and object-level checks to list/read/mutate/export/execute/approve endpoints. Elevated platform-wide access must be explicit and auditable.
6. Add cross-tenant API tests for each critical resource family, including background work and artifacts.

**Exit checks:** a user in tenant A cannot discover, infer, retrieve, mutate, execute against, approve or export tenant B resources; existing single-tenant data remains accessible after migration.

### Phase 4 — Deployment approval and honest capability state

**Immediate safety step:** until a real provider is configured, have deployment capability/status return **unavailable or simulated** and reject requests that would be represented as a real deployment. Preserve simulation only as explicitly labelled demo behavior.

**Work:**

1. Add persisted approval records linked to tenant, requester, approver, plan hash, artifact digest, policy decision, environment/target, expiry, revocation and immutable audit events.
2. Separate request and approval permissions; enforce separation of duties and explicit production authority server-side. A request body cannot confer its own authorization.
3. Verify server-stored approval identity and bindings at execution; prevent replay and stale-plan/artifact use.
4. Define a deployment provider interface and capability/configuration contract. Implement no provider as the default; report unavailable if none is configured.
5. Before an operational provider is enabled, create/use a real immutable build artifact and deploy that exact digest. Verify provider responses, real target health, traffic changes and rollback. Never synthesize IDs/logs/status as evidence.
6. Update UI types and views to distinguish simulated, unavailable, pending approval, deployed, unhealthy and rolled back states.

**Provider decision:** Docker is the first candidate because Docker is already used locally, but it must not be enabled as a release provider until artifact storage, target configuration, isolation, actual health probes and rollback semantics are designed and tested. Kubernetes/cloud adapters remain future integrations, not assumed defaults.

**Exit checks:** approval bypass/self-approval/replay/expiry/hash/artifact/production tests pass; unconfigured deployment is unavailable; provider success means a real target has been changed and checked.

### Phase 5 — Sensitive-file inventory and consent

**Work:**

1. Separate path/metadata inventory from content inspection. The inventory stage must not open candidate sensitive files.
2. Persist per-file classifications and consent decisions with tenant, actor, purpose, decision and timestamps.
3. Gate every read path in the backend (discovery, scanner inputs, agent filesystem tools, reports) on that exact decision. Denied/cancelled files stay excluded for that assessment.
4. Return only redacted finding metadata; never place secret content in model context or logs.
5. Add tests for allowed/denied/expired/mismatched-file consent, normal files continuing to scan, archive path traversal, symlinks, bombs, malformed inputs and size/count/nesting limits.

**Exit checks:** static audit of content reads shows no bypass around the permission service; denial never opens file bytes; archive safety tests pass.

### Phase 6 — Immutable source/build/evidence chain

**Work:**

1. Introduce source snapshot identity and digest, resolved Git commit SHA, build-run record, immutable artifact record and provider/tool image version/digest using existing models where they fit.
2. Persist normalized execution provenance and evidence references/hashes with organization/project, source, assessment, policy version, tool version, environment and timestamps.
3. Verify evidence bytes against stored hashes before policy evaluation and Passport generation; record missing/corrupt evidence as invalid, never as absent-but-good.
4. Bind the exact artifact digest used in QA/security to Passport, approval and deployment. Prevent rebuild/substitution between qualification and deployment.
5. Migrate storage incrementally and add lifecycle/retention configuration before moving large artifacts to an object store.

**Exit checks:** an end-to-end test can traverse source digest → build artifact digest → test evidence → Passport → deployed digest and detects substitution at every edge.

### Phase 7 — Backend quality, frontend truth, and vertical slice

**Work:**

1. Expand backend tests for auth, tenant scopes, intake, jobs/recovery/cancellation, adapters, evidence and deployment based on prior phases. Add DB migration tests and keep external services mocked.
2. Make CI run the backend suite and existing frontend type/unit/build checks. Add lint/static checks only where tool configuration is present or deliberately introduced.
3. Update UI from authoritative API outcomes; show actual evidence references, mandatory blockers, policy version, artifact digest, approval actor and provider state. Keep the existing design system.
4. Execute the supported local web/API workflow with real Docker/scanner dependencies when available. Record which integrations are absent and report blocked/unavailable honestly.
5. Update README, `.env.example`, API compatibility notes and M0–M5 status from observed test/integration results.

**Exit checks:** CI passes; a web/API sample proceeds from source to evidence-backed release decision; unavailable integrations produce blocked/unavailable outcomes; UI and backend agree on status.

## 4. Cross-phase safety rules

- Database changes get Alembic migrations and backward-compatible data backfill where feasible.
- Existing modified files are reviewed before edits; no broad formatting or refactors are included.
- Tests are added before or alongside meaningful behavior changes; run focused tests after each phase and wider checks at integration points.
- A real provider or external service is tested only when configured. Otherwise tests assert the explicit unavailable state.
- Do not enable production deployment, auto-approval, or AI-authored release decisions as a workaround for missing infrastructure.
- No test pass or milestone completion is claimed without an actual command result.

## 5. Delivery order and known dependencies

```text
Phase 1 governance ─┬─> Phase 2 Passport ─┐
                    └─────────────────────┼─> Phase 4 approvals/provider
Phase 3 tenancy ──────────────────────────┤
Phase 5 consent ─────> Phase 6 provenance ┘
                         └───────────────> Phase 7 end-to-end + readiness
```

Phase 1 is first because Passport/deployment must not consume an unsafe release decision. Tenant identity (Phase 3), source consent (Phase 5), and provenance (Phase 6) are prerequisites for production-grade cross-customer assurance. Phase 4 can immediately disable misleading behavior, but a real provider must wait for artifact provenance. Phase 7 verifies integration across all prior work.

## 6. Scope boundary

This is a multi-phase production-readiness program, not a single safe patch. The first implementation increment should be Phase 1 plus the immediate deployment truthfulness guard from Phase 4. Do not claim M0–M4 complete until each phase's exit checks have passed. Additional cloud providers, full enterprise SSO, high-risk microVM isolation, and production traffic management remain out of scope until a design partner/provider and operational environment are explicitly configured.

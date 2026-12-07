# AgnoGuard blueprint gap audit

**Audit date:** 4 December 2026  
**Compared against:** `AgnoGuard_From_Scratch_Architecture_and_Implementation_Blueprint.docx` (prepared December 2026)  
**Repository baseline:** `main`, `3a996e5` (`Clean up README.md with run instructions and remove docs and test files`)  
**Inspection type:** read-only static review of the current working tree. No tests, builds, or application workflows were run.

## Executive assessment

AgnoGuard is a substantial local-first prototype with a React/TypeScript UI, FastAPI backend, SQLAlchemy/Alembic persistence, ZIP/GitHub intake, Docker-backed builds and scanner adapters, mobile test paths, background jobs, agent orchestration, reporting, and governance/deployment domains. It has notably more feature breadth than the blueprint's recommended first vertical slice.

It is **not yet ready to make dependable release-eligibility or deployment claims**. The largest blockers are in deterministic governance, signing-key failure behavior, deployment approval/execution, tenant assignment, and the lack of a backend test suite in the checked-in tree. Several architecture-shaped modules exist, but some of the deployment and autonomy paths are scaffolding or simulation rather than operational integrations.

| Blueprint milestone | Current position | Evidence-based assessment |
| --- | --- | --- |
| M0 Foundation | **Partial** | Intake, discovery, database migrations, Docker-backed execution, jobs, and agent registry exist. Tenant/project identity is incomplete; immutable source snapshot/provenance and a complete backend test suite are not established. |
| M1 QA workforce | **Partial** | API, UI, performance, security and deployment-related adapters and a workflow UI exist. Coverage, test-oracle quality, independent QA review, and executable backend validation are incomplete. |
| M2 Security workforce | **Partial** | Static scanners, dependency scanning, passive web scan, API security and Android checks exist. Sensitive-file consent, validated-finding lifecycle, and end-to-end authorization/evidence guarantees are not complete. |
| M3 DevOps foundation | **Not operational** | Plans and deployment records are modeled, but the strategy handlers synthesize container IDs/logs and do not provision or switch real workloads. |
| M4 Controlled production release | **Prototype only** | Policy and passport modules exist, but the policy can overstate readiness and approval is caller-controlled. Production promotion/rollback controls are not safe to rely on. |
| M5 Enterprise expansion | **Early scaffolding** | Organization, role, OIDC, observability and deployment concepts are present, but the active user/product model and routes remain largely single-workspace/legacy-role oriented. |

## Critical findings

### P1 — Release policy can pass without evidence or completed checks

`backend/app/governance/policy_engine.py:122` defaults a missing evidence audit report to `audit_passed=True`. Its only incomplete-check handling at line 165 selects checks whose outcome is `not-run` and status is `blocked` or `failed`; skipped checks are not included. `backend/app/governance/scoring.py:31-32` awards a QA score of 100 when there are no QA checks. The policy does not require any mandatory check or any evidence item to exist before computing an eligible result (`policy_engine.py:168`). The declared `require_sandbox_healthy` profile setting is not enforced in that evaluator.

**Impact:** an empty, incomplete, or deliberately skipped workflow can receive a `pass` if its remaining empty/default values satisfy the profile. This conflicts with the blueprint's release states and explicit rule that missing/skipped mandatory evidence is inconclusive, never a pass. Do not use this evaluator as a release gate until it fails closed on missing checks, skipped mandatory checks, absent evidence audit, and missing sandbox/readiness requirements.

### P1 — Passport verification falls back to a public signing key

`backend/app/governance/passport.py:88-96` reads the local signing-key file but falls back to the constant `agnoguard_default_provenance_secret_key_v1` if the file is missing or cannot be read.

**Impact:** anyone who knows the code can produce a valid HMAC for a forged passport in this condition. The execution service relies on passport verification (`backend/app/deployments/execution.py:64-75`), so the fallback defeats the integrity gate. Missing/unreadable key material should stop signing and verification, with explicit key provisioning/rotation rather than a public fallback.

### P1 — Deployment approval is self-issued and its token is not verified

`backend/app/api/deployments.py:84-101` exposes approval to any `current_user`, not a separate approver role or permission. It accepts a client-supplied plan and decision and returns a newly generated approval record. The record is not persisted as an authoritative approval. `backend/app/deployments/execution.py:105-143` checks that an approval object says `approved`, has not expired, and contains the matching plan hash, but does not verify its `token` or obtain the approval from trusted server-side state. The approval token is a plain SHA-256 digest of public fields (`execution.py:57-59`).

**Impact:** a signed-in tester can approve their own deployment; an approval is not cryptographically authenticated or independently attributable. The production override is a caller-provided boolean. This does not satisfy the blueprint's human-approval, separation-of-duties, or impact-boundary requirements.

### P1 — Deployment strategies report success without deploying an application

`backend/app/deployments/strategies.py:58-91` generates synthetic container IDs, appends “started successfully” to a log, and calls health monitors; the shown Blue-Green handler does not start a container or route traffic. Its rollback method (`strategies.py:113-129`) also returns a success record without performing rollback. The other strategy handlers follow the same simulated pattern. The API persists these records as deployments (`backend/app/api/deployments.py:115-143`).

**Impact:** the UI/API can present a simulated action as a real staging or production deployment. Treat this domain as a demo/prototype; disable or clearly label execution and rollback as simulated until a real deployment adapter, artifact identity binding, and verified health/rollback path exist.

### P1 — Organization tenancy is not wired through product creation and authorization

The user and product models default `organization_id` to `org_default` (`backend/app/models.py:38,64`). Both ZIP and GitHub registration construct `Product` with `owner_id` but no organization ID (`backend/app/api/products.py:196-202,227-235`). Listing filters products to the user's organization (`products.py:139-146`), while direct reads call `verify_tenant_boundary` (`products.py:128-136`). The account creation/update schemas have no organization assignment field (`backend/app/schemas.py:65-76`), and the active auth layer uses only `admin`, `tester`, and `viewer` (`backend/app/security.py:15-18,203-214`); its `require_admin` is global/legacy-role based.

**Impact:** organization-scoped users can create products that default to `org_default`, then lose visibility/access to those products; users sharing that default organization are not isolated from one another. Organization records and an enterprise permission matrix do not by themselves make tenant isolation operational. Until membership, organization assignment, and route-level object scoping are consistent, do not treat the product as multi-tenant.

## High-priority gaps

### P2 — Discovery reads source-file contents before a per-file consent decision

`backend/app/products/discovery.py:148-155` loops over all discovered files and calls `_read_text` to identify environment variables and key-like strings. Other discovery passes also read source files (`discovery.py:266,302,312,325,331`). The blueprint section 8.2 requires sensitive-file classification and a backend-enforced, file-specific decision before opening likely secret-bearing files.

**Impact:** uploaded `.env` and credential files can be opened during routine discovery without a consent record. The current read is for parsing rather than explicitly sending file bodies to a model, but it still violates the stated file-access boundary. Inventory/classify first and exclude sensitive candidates until an audited decision allows a narrowly scoped read.

### P2 — Backend CI is configured but its test target is absent in the repository tree

`backend/pyproject.toml:40-42` points pytest to `backend/tests`; no such tracked directory was found. `.github/workflows/ci.yml` runs `uv run pytest -q -m "not network and not docker"` on every push and pull request. The frontend has focused Vitest tests, but the backend's key policy, tenant, archive, job-recovery, and adapter behaviors have no visible project test suite in this tree.

**Impact:** backend CI is likely to fail with no tests collected, and regressions in the highest-risk behavior are not guarded. This is a static finding; the CI job was not executed.

### P2 — Artifact and evidence provenance do not meet the blueprint's release contract

The code stores test-run artifacts and hashes locally (`backend/app/testing/evidence.py`) and retains repository reference metadata (`backend/app/models.py:60-90`), but the inspected core records do not demonstrate a complete immutable source snapshot manifest, build artifact digest, tool image digest, policy version, and tenant/project binding on every execution. The deployment evidence manifest hashes a generated JSON record, not the deployed application artifact (`backend/app/deployments/execution.py:168-194`).

**Impact:** the current evidence can help explain a run, but it does not yet prove that a specific source revision produced the exact artifact later assessed and deployed, as required for a Release Passport.

### P2 — The active product is wider than the blueprint's validated first slice

The blueprint recommends web/API ZIP/GitHub intake, isolated builds, QA, baseline security, evidence-backed policy, and staging as the first vertical slice, with native mobile and enterprise breadth later. AgnoGuard already exposes mobile, custom agents, organization dashboards, autonomous workflows, release passports, and deployment operations. The local data directory also contains multiple test application workspaces. The feature breadth is real, but it increases the number of safety boundaries to validate before product claims are dependable.

**Impact:** prioritize a single, repeatable web/API lifecycle and its evidence/security gates before adding more adapters or promoting enterprise/deployment features.

## What is already in place

- **Application shell and API:** React + TypeScript/Vite frontend, FastAPI REST/SSE API, typed frontend services, and authenticated UI flows.
- **Persistence:** SQLAlchemy models, a chain of Alembic migrations, SQLite for local use and PostgreSQL setup for the Windows desktop workflow.
- **Source intake:** ZIP validation/extraction helpers, GitHub archive download and reference resolution, product discovery, and source workspace handling.
- **Execution:** background database-backed jobs, Docker sandbox helpers, runtime profiles, build lifecycle, resource constraints, and scanner containers. Docker launch helpers include non-root/cap-drop/no-new-privileges and resource limits in multiple paths (`backend/app/sandbox/docker.py`).
- **Assessment adapters:** API, browser/UI, performance, security, Android and deployment-related adapters with result/evidence presentation.
- **AI/orchestration:** model provider abstractions, agent registry/runtime, workflow state, approvals, execution events, and a deterministic legacy assessment policy.
- **Security basics:** password hashing, session cookies, login throttling, secret encryption, output redaction helpers, safe archive extraction checks, and read-only GitHub token configuration.
- **Operational tooling:** Windows startup/stop scripts, `.env.example`, CI workflow, migrations, observability helpers and runtime health/readiness endpoints.

These are significant foundations. Their presence should be described as implemented code paths, not as proof that every path is production-ready or independently validated.

## Audit coverage and limitations

Reviewed the blueprint's architecture, security, execution, governance, data model, roadmap, testing, and definition-of-done sections; repository layout and README; backend settings/auth/models/routes/migrations; intake/discovery/sandbox/job and test adapter code; agent/orchestration and governance/passport/deployment paths; frontend API wiring and test inventory; and CI configuration.

The working tree was already heavily modified before the audit began, including `.env.example`, backend auth/agent/orchestration/security-related code and frontend screens. No application/source files were changed; this audit report was added at the repository root. Findings describe the current on-disk tree, which may differ from `HEAD`; the full set of pre-existing modifications should be reviewed and committed or reverted deliberately before using this audit as a release baseline.

No tests, builds, dependency audits, live HTTP checks, Docker runs, emulator runs, or deployment exercises were performed. This is a broad static audit, not a penetration test or certification. The attached blueprint is treated as the requested comparison standard; its recommendations are not instructions to modify the application.

## Recommended order of work

1. **Close release-gate defects:** require planned mandatory checks, disallow empty-evidence passes, make skipped/blocked/unknown outcomes inconclusive, and enforce sandbox/target readiness.
2. **Fix trust and authorization:** remove the public passport-key fallback; persist and authenticate approvals; implement separation of duties and explicit production authority; wire organization membership and product ownership through every create/list/read/action route.
3. **Draw truthful product boundaries:** mark deployment/rollback as simulated or disable them until a real provider adapter is connected; ensure UI status never implies work happened when it did not.
4. **Protect source intake:** classify sensitive files without reading contents; add per-file backend permission decisions; bind every run to a source snapshot/commit and artifact digest.
5. **Restore backend quality gates:** add the missing backend test suite for policy, auth/tenant boundaries, archive safety, job recovery/cancellation, scanner result semantics, passport signing, and deployment approval. Then run CI and a complete web/API vertical slice.
6. **Freeze the first vertical slice:** document supported frameworks and failure states, record tool versions/image digests, and only then expand into production release or additional enterprise/mobile claims.

## Remediation progress

The findings above describe the inspected baseline, not all the current working-tree behavior. A subsequent remediation increment changed the following:

- Release eligibility now fails closed on empty/missing mandatory checks, incomplete evidence audit, missing evidence, mocked execution, missing release identity/digests, and unhealthy required sandbox state. Unknown or skipped mandatory checks remain inconclusive. Assessment/report verdicts remain separate from the release passport verdict.
- Passport signing now requires an explicitly configured key ring and active key ID; the public fallback is removed. Versioned key IDs support rotation, legacy unversioned passports fail verification, and passport API issue/verify events are audited.
- ZIP and GitHub product creation now copies the authenticated user's organization ID onto the product.
- Deployment execution and rollback API calls now return HTTP 503 until a real provider and persisted independent approval workflow exist.
- Variable-name discovery skips configured sensitive filenames without opening them; explicit per-file consent is still not implemented.
- Backend tests have been added. Latest run: **21 passed**. `git diff --check` passed with only line-ending normalization warnings on pre-existing CRLF files.

The remaining findings are still material: users may still share the legacy default organization; organization/project membership and route coverage are incomplete; source snapshot and build artifact digests are not yet produced, so new release passports cannot become eligible; approval planning/UX still needs an explicit unavailable state; per-file consent is absent; and frontend/CI plus a real end-to-end vertical slice have not been verified. This remains a static audit and partial remediation, not a production-readiness certification.

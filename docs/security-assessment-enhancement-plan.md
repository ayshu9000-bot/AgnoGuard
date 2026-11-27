# AgnoGuard Security Engineering Enhancement Plan
## Transforming AgnoGuard into an Autonomous, Multi-Tier Security Verification & Penetration Testing Engine

**Document Version:** 1.0.0  
**Target Milestone:** AgnoGuard Security Core v2.0  
**Scope:** Architecture, Subgraphs, Tool Adapters, Reachability Engine, Safe Active Pentesting, Automated Remediation, and Governance

---

## 1. Executive Vision & Objectives

While specialized tools like PentAGI focus strictly on offensive penetration testing through unconstrained tool loops, **AgnoGuard's mission is to provide rigorous, production-grade security verification and governance across the entire Software Development Lifecycle (SDLC)**.

To transform AgnoGuard's current baseline security checks (Semgrep, Gitleaks, OSV/Trivy, passive ZAP) into an industry-leading security intelligence engine, we are enhancing the Security Organization subgraph across **7 strategic pillars**:

1. **Intelligent Reachability Analysis**: Verify whether vulnerable third-party dependencies and tainted source methods are actually reachable in the call graph.
2. **Authenticated & Active DAST / API Security**: Transition from passive spiders to OpenAPI-driven, stateful, authenticated API security testing (IDOR, BOLA, injection, mass assignment).
3. **Automated Threat Modeling**: Synthesize discovered architecture, endpoints, datastores, and authentication boundaries into STRIDE threat models.
4. **Autonomous Offensive Verification (Safe Red Teaming)**: Author safe, deterministic Proof-of-Concept (PoC) verification probes inside isolated sandboxes to confirm exploitability without risking data loss.
5. **AI Automated Remediation (Blue Team)**: Generate verified code diffs and dependency upgrade patches, with automated regression testing.
6. **Container & Cloud Attack Surface Auditing**: Deep configuration audits for Kubernetes manifests, Dockerfiles, Linux capabilities, and container escape vectors.
7. **Adviser Supervision & Self-Healing Execution**: Introduce real-time mentor supervision, tool loop detection, and automatic recovery patterns inspired by autonomous agent architectures.

```mermaid
flowchart TD
    subgraph Intake["1. Security Intake & Discovery"]
        SRC["Source Code & Lockfiles"] --> DISC["Architecture & Surface Discovery"]
        SPEC["OpenAPI / Swagger Specs"] --> DISC
        DOCK["Dockerfiles & Compose"] --> DISC
    end

    subgraph Static["2. Static & Supply Chain Layer"]
        DISC --> SAST["Semgrep Advanced Rulepacks"]
        DISC --> SECRETS["Gitleaks + Entropy Detector"]
        DISC --> SCA["OSV / Trivy Dependency Scanners"]
        DISC --> IAC["Trivy & Hadolint IaC Audits"]
    end

    subgraph Reachability["3. Reachability & Triage Engine"]
        SAST --> REACH["Reachability Agent (Call-Graph Analyzer)"]
        SCA --> REACH
        REACH --> NOISE["Filter Unreachable Noise (90% Drop)"]
        REACH --> CRIT["Actionable Critical Findings"]
    end

    subgraph Dynamic["4. Dynamic & Active Security Layer"]
        CRIT --> SANDBOX["Isolated Docker Target Sandbox"]
        SANDBOX --> DAST["Active DAST & BOLA/IDOR Fuzzing"]
        SANDBOX --> AUTH["Auth & JWT Tampering Probes"]
        SANDBOX --> POC["Safe PoC Exploitability Verification"]
    end

    subgraph Remediation["5. Remediation & Governance"]
        POC --> FIX["Remediation Agent (Auto-Patch Diff)"]
        FIX --> REGRESS["QA Regression Validation"]
        REGRESS --> AUDIT["Independent Evidence Auditor (SHA-256)"]
        AUDIT --> PASSPORT["Policy Engine & Release Passport"]
    end
```

---

## 2. Gap Analysis: Current State vs. Target State

| Dimension | AgnoGuard Current State (v1.0) | Target Security Engine (v2.0) |
| :--- | :--- | :--- |
| **SAST** | Pinned Semgrep `p/default` ruleset, generic regex matching. | Context-aware Semgrep rules, taint tracking (sources $\rightarrow$ sanitizers $\rightarrow$ sinks), OWASP Top 10 & CWE Top 25 coverage. |
| **Dependency SCA** | Direct version lookup in OSV-Scanner and Trivy. | **Reachability Analysis**: Discards vulnerable packages whose functions are never called by product code. |
| **Secrets Detection** | Static pattern match via Gitleaks with redaction. | Pattern matching + high-entropy detection + canary token validation. |
| **DAST & Web** | Passive 1-minute OWASP ZAP spider (headers, cookies). | **Active, Authenticated DAST**: Session crawling, form testing, header injection, and CORS/CSRF auditing. |
| **API Security** | GET parameter schema fuzzing via Schemathesis. | **API Security Suite**: BOLA/IDOR verification, mass assignment, broken authentication, rate-limit bypassing. |
| **Threat Modeling** | Not implemented (marked as missing). | Automated **STRIDE / PASTA Threat Modeling** based on discovered routes, databases, and trust boundaries. |
| **Exploit Verification** | Assumes all high-severity findings are real. | **Autonomous PoC Verification**: Probes sandbox with controlled test vectors to verify exploitability. |
| **Remediation** | Finding description with generic recommendations. | **Automated Fix Generation**: Produces unified diff patches and runs automated test suites to verify no regressions. |
| **Supervision** | Sequential node execution with recursion limits. | **Supervised Agent Loops**: Adviser mentor intercepts repeated failures or malformed scanner outputs. |

---

## 3. Pillar-by-Pillar Implementation Specifications

### Pillar 1: Reachability & Call-Graph Verification Engine

#### 1.1 Objective
Eliminate developer alert fatigue by mathematically proving whether a reported CVE in a third-party library is reachable from the application's actual entrypoints.

#### 1.2 Architecture & Flow
1. **Dependency Extraction**: Parse lockfiles (`requirements.txt`, `poetry.lock`, `package-lock.json`, `go.sum`).
2. **AST & Call Graph Generation**:
   * **Python**: Build an AST call graph using `pyan3` / `ast` visitor to map user code imports to function calls.
   * **JavaScript/TypeScript**: Parse with `@babel/parser` or TypeScript compiler API to trace import bindings.
3. **CVE Method Mapping**: Query the Open Source Vulnerability (OSV) database or GitHub Advisory Database for the specific vulnerable functions/methods associated with the CVE.
4. **Reachability Determination**:
   * If the vulnerable function is directly or transitively called: **Confirmed Reachable (High Priority)**.
   * If the library is imported but the vulnerable sub-module/function is uncalled: **Dormant / Unreachable (Deprioritized to Info)**.

#### 1.3 Implementation Artifacts
* Create `backend/app/testing/reachability/callgraph.py`
* Create `backend/app/testing/reachability/reachability_agent.py`
* Register in `backend/app/orchestration/subgraphs/security_subgraph.py` as `security_reachability_node`.

---

### Pillar 2: Active & Authenticated API Security Fuzzing

#### 2.1 Objective
Move beyond simple schema conformance testing to detect critical API vulnerabilities: Broken Object Level Authorization (BOLA/IDOR), Mass Assignment, and Authentication Failures.

#### 2.2 Capabilities to Add
1. **Authenticated Session Handling**:
   * Accept seed test credentials (e.g. `test_user_a`, `test_user_b`) via `ProductSettingsDrawer`.
   * Automatically authenticate and maintain session tokens / JWT headers across requests.
2. **BOLA / IDOR Verification**:
   * Identity Switch Test: Request object `resource/{id}` belonging to User A using the authorization token of User B.
   * If status code returns `200 OK` with sensitive payload $\rightarrow$ Flag **CRITICAL: BOLA Vulnerability**.
3. **Mass Assignment Testing**:
   * Inject unexpected administrative parameters into mutation endpoints (`POST /api/users`, `PUT /api/profile`):
     * `{"isAdmin": true}`, `{"role": "admin"}`, `{"verified": true}`
   * Inspect response and state to verify if unauthorized state change occurred.
4. **JWT Security Audit**:
   * Test algorithm confusion attacks (`"alg": "none"`).
   * Test signature stripping and expired token acceptance.

#### 2.3 Implementation Artifacts
* Enhance `backend/app/testing/adapters/schemathesis_adapter.py` with security checks:
  * `--check=all` including negative test cases.
* Create `backend/app/testing/adapters/api_security_adapter.py`.

---

### Pillar 3: Automated Threat Modeling Agent

#### 3.1 Objective
Automatically generate an architectural threat model using the STRIDE methodology (Spoofing, Tampering, Repudiation, Information Disclosure, Denial of Service, Elevation of Privilege) before executing active scans.

#### 3.2 Methodology
1. **Ingest Application Discovery Profile**:
   * Input: Identified tech stack, public endpoints, authentication methods, databases, external network calls.
2. **Boundary Analysis**:
   * Identify trust boundaries: Client $\leftrightarrow$ API Gateway $\leftrightarrow$ Microservice $\leftrightarrow$ Database.
3. **STRIDE Synthesis**:
   * For each exposed endpoint and data store, assess threat vectors and recommend mitigation controls.
4. **Output Contract**:
   * Generate `ThreatModelRecord` containing assets, boundaries, threat vectors, and recommended security test focus areas.
   * Render visually in the frontend under the Security tab.

#### 3.3 Implementation Artifacts
* Create `backend/app/orchestration/threat_modeling.py`
* Add `ThreatModelRecord` to `backend/app/orchestration/schemas/state_schemas.py`
* Add UI visualization component `frontend/src/features/security/ThreatModelViewer.tsx`.

---

### Pillar 4: Safe Autonomous Red Teaming & PoC Verification

#### 4.1 Objective
When static or dynamic analysis detects a potential critical vulnerability (e.g. SQL Injection, Path Traversal, Command Injection), author a safe, bounded Proof-of-Concept to verify whether it can actually be exploited in the target sandbox.

#### 4.2 Safety Constraints & Guardrails
* **Strict Target Allowlisting**: PoCs run **only** against the isolated Docker sandbox target (`127.0.0.1:<port>`). External networks are strictly blocked.
* **Non-Destructive Payloads Only**:
  * For SQLi: Time-based delays (`SLEEP(2)`) or non-destructive mathematical truth queries (`' OR 1=1 --`), never `DROP` or `DELETE`.
  * For Path Traversal: Probing for known non-sensitive sandbox markers (e.g. `/etc/issue` or `/app/health`), never writing or overwriting files.
  * For SSRF: Directing probes to a local loopback echo server, never cloud metadata endpoints (`169.254.169.254` is blocked).
* **Evidence Capture**: Every PoC execution logs HTTP raw request, raw response, status code, latency, and response excerpt with SHA-256 evidence hashing.

#### 4.3 Implementation Artifacts
* Create `backend/app/testing/adapters/poc_verifier.py`
* Integrate into `Security Lead Agent` reasoning cycle in `backend/app/agent_platform/agents/security_lead.py`.

---

### Pillar 5: Automated Remediation & Patch Generation (Blue Team)

#### 5.1 Objective
Empower developers by not just reporting vulnerabilities, but generating verified, syntactically correct unified diff patches and testing them for regressions.

#### 5.2 Remediation Workflow
```mermaid
sequenceDiagram
    participant Sec as Security Lead Agent
    participant Rem as Remediation Agent
    participant Work as Sandbox / Workspace
    participant QA as QA Lead Agent
    participant Policy as Policy Engine Agent

    Sec->>Rem: Dispatched Finding (e.g. CWE-89 SQLi in auth.py)
    Rem->>Work: Read Source File & Context
    Rem->>Rem: Synthesize Parameterized Query Fix (AST / Diff)
    Rem->>Work: Apply Unified Diff to Temporary Branch
    Rem->>QA: Request Quick Regression Run (Unit Tests)
    QA-->>Rem: Tests Passed (0 Regressions)
    Rem->>Policy: Propose Verified Patch Artifact
    Policy-->>Sec: Patch Attached to Finding
```

1. **Vulnerability Diagnosis**: Analyze rule ID, location, source excerpt, and CWE mitigation guidelines.
2. **Unified Diff Generation**: Generate drop-in replacement patch (e.g. switching `db.execute(f"SELECT * FROM users WHERE id = '{uid}'")` to parameterized query `db.execute("SELECT * FROM users WHERE id = :uid", {"uid": uid})`).
3. **Automated Verification**:
   * Apply patch to a temporary workspace branch.
   * Run existing unit and API test suites.
   * Rerun Semgrep/Gitleaks on patched file to confirm finding is resolved.
4. **Artifact Delivery**: Deliver verified patch in assessment results for one-click developer download or pull request creation.

#### 5.3 Implementation Artifacts
* Create `backend/app/testing/remediation/patch_generator.py`
* Enhance `backend/app/agents.py` with `remediation-agent` (`Remediation Agent`).
* Add `PatchDiffViewer.tsx` to the frontend Results tab.

---

### Pillar 6: Container & Infrastructure Security (Supply Chain)

#### 6.1 Objective
Ensure container images, Dockerfiles, and orchestration manifests adhere to CIS benchmarks and least-privilege principles.

#### 6.2 Capabilities
1. **Dockerfile Linting & Security Rules**:
   * Integrate `Hadolint`:
     * Disallow untagged `latest` base images.
     * Flag `USER root` executions.
     * Flag unnecessary package installations and missing `--no-cache` flags.
     * Flag secret leakages in `ARG` or `ENV` directives.
2. **Container Runtime Vulnerability Scanning**:
   * Run `Trivy` on generated sandbox images:
     * Scan OS packages (Debian/Alpine libraries) for unpatched CVEs.
     * Scan embedded language libraries.
3. **Software Bill of Materials (SBOM)**:
   * Automatically generate CycloneDX SBOM JSON for every analyzed container.
   * Store SBOM in the evidence vault with SHA-256 verification.

---

### Pillar 7: Supervisor & Self-Healing Execution Patterns

#### 7.1 Objective
Borrowing from PentAGI's supervision design, prevent scanners and agents from hanging, repeating identical failures, or corrupting state summary.

#### 7.2 Core Mechanics
1. **Tool Budgeting & Hard Execution Limits**:
   * Static scans: 300s timeout.
   * Active DAST: 600s timeout with rate limiting (max 20 req/sec).
   * Hard limits on tool invocations to avoid runaway LLM loops.
2. **Reflector Pattern on Tool Failure**:
   * If a tool adapter encounters an exit code error (e.g. ZAP spider timeout or Semgrep syntax crash):
     * The `Security Lead Agent` receives structured diagnostics: `{tool: "semgrep", error: "syntax error on file X", code: 2}`.
     * Automatically attempts remediation (excluding corrupted file from scan path, falling back to basic rules) rather than halting the workflow.
3. **Large Output Chunking**:
   * Scans producing > 100 findings store full output to evidence storage (`data/evidence/...`) and inject only top-ranked critical/high findings into working context.

---

## 4. Phase-by-Phase Development Roadmap

### Phase 1: Core Toolchain & Reachability Engine (Weeks 1–3)
- [ ] Upgrade Semgrep rulepacks to full OWASP Top 10 rules.
- [ ] Implement `callgraph.py` AST analyzer for Python and TypeScript.
- [ ] Connect reachability engine to OSV-Scanner and Semgrep outputs.
- [ ] Add unit tests verifying that dormant vulnerabilities are filtered from critical blockers.

### Phase 2: Active API Security & Authenticated DAST (Weeks 4–5)
- [ ] Add session authentication configuration to `ProductSettingsDrawer`.
- [ ] Implement IDOR / BOLA and mass-assignment fuzzers in `api_security_adapter.py`.
- [ ] Integrate OWASP ZAP active scan policies (strictly gated behind user approval).
- [ ] Implement target host scope enforcement (fail-closed if target is external).

### Phase 3: Autonomous PoC Verifier & Safety Guardrails (Weeks 6–7)
- [ ] Implement `poc_verifier.py` with non-destructive payloads.
- [ ] Add strict approval gate in LangGraph before launching any dynamic verification probe.
- [ ] Log raw HTTP request/response evidence with cryptographic SHA-256 hashes.

### Phase 4: Automated Threat Modeling & STRIDE Synthesis (Week 8)
- [ ] Implement `threat_modeling.py` node in `security_subgraph.py`.
- [ ] Define `ThreatModelRecord` in Pydantic state schemas.
- [ ] Create `ThreatModelViewer.tsx` frontend component.

### Phase 5: Automated Remediation & Patch Verification (Weeks 9–10)
- [ ] Implement AST-based patch generator for common CWEs (SQLi, XSS, Secret removal).
- [ ] Implement workspace branching to test proposed diffs with pytest.
- [ ] Expose unified diff viewer and download action in the frontend.

---

## 5. Security & Safety Principles

1. **Defense-in-Depth & Non-Destructive**: AgnoGuard operates as an engineering gatekeeper. Active checks must never corrupt databases, overwrite files, or send denial-of-service traffic.
2. **Human Approval for Active Operations**: Any active scan, DAST payload, or PoC verification requires explicit user sign-off in the UI before execution.
3. **Zero Untrusted Code on Host**: Every scanner, probe, and fuzzer executes inside throwaway Docker containers with dropped capabilities, read-only root filesystems, and strict CPU/memory limits.
4. **Deterministic Policy Gate**: LLMs assist in discovery and remediation, but the release verdict is rendered strictly by the Zero-AI Policy Engine.

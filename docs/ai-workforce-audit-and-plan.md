# AgnoGuard — AI Engineering Workforce Repository Audit & UI Plan

## 1. Existing Agent Inventory

AgnoGuard currently defines **15 unique agent definitions** across two registries that merge in `backend/app/agent_platform/registry.py`:
- **5 Runnable `AgentBase` implementations** registered at startup in `backend/app/api/agents.py` (executable via `POST /api/v1/agents/{id}/runs`).
- **5 Built Embedded / Deterministic agents** defined in `backend/app/agents.py` (`built=True`, invoked internally by assessment pipelines and subgraphs rather than standalone `AgentRun` triggers).
- **5 Planned agents** defined in `backend/app/agents.py` (`built=False`, non-executable).

| ID | Name | Category | Built | Runnable (`AgentBase`) | Uses AI | Rule / Constraint |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| `orchestrator-agent` | Orchestrator Agent | `planning` | Yes | **Yes** | Yes | Advisory only; recommends specialists; never executes. |
| `qa-lead` | QA Lead | `testing` | Yes | **Yes** | Yes | Advisory only; analyzes test results, never executes tests. |
| `security-lead` | Security Lead | `security` | Yes | **Yes** | Yes | Advisory only; analyzes findings, never executes scans. |
| `devops-lead` | DevOps Lead | `deployment` | Yes | **Yes** | Yes | Advisory only; assesses readiness, never deploys. |
| `testing-agent` | Testing Agent | `planning` | Yes | **Yes** | Yes | Proposes test plans only; human approves; limits enforced. |
| `orchestrator` | Orchestrator | `planning` | Yes | No (Pipeline) | No | Fixed deterministic execution order. |
| `ui-journeys` | UI Journey Agent | `testing` | Yes | No (Subgraph/Check) | Yes | Checked steps; no form submission without approval. |
| `api-actions` | API Action Agent | `testing` | Yes | No (Subgraph/Check) | No | `GET` only; follows OpenAPI IDs; fixed code. |
| `failure-explainer` | Failure Explainer | `monitoring` | Yes | No (Check/Job) | Yes | Advisory; explains build/test failures. |
| `policy-engine` | Policy Engine | `security` | Yes | No (Governance) | No | Deterministic `PASS`, `FAIL`, or `INCONCLUSIVE`. |
| `remediation` | Remediation Agent | `security` | **No** | No | Yes | *Planned* — finding to diff; scanner must confirm. |
| `upgrade` | Upgrade Agent | `deployment` | **No** | No | Yes | *Planned* — package/runtime upgrades in sandbox. |
| `developer` | Developer Agent | `planning` | **No** | No | Yes | *Planned* — issue to plan, diff, and tests. |
| `reachability` | Reachability Agent | `security` | **No** | No | Yes | *Planned* — checks if vulnerable code is reachable. |
| `ops` | Ops Agent | `monitoring` | **No** | No | Yes | *Planned* — log/metric pattern analysis. |

---

## 2. Mapping of Existing Agents & Subgraphs to Proposed Roles

### Master Engineering Orchestrator
- **Orchestration Core:** `orchestrator-agent` (`OrchestratorAgent`), `orchestrator`, and `build_master_graph()` in `backend/app/orchestration/graph.py` coordinating `qa_organization`, `security_organization`, `devops_organization`, `human_approval_gate`, `collaboration`, `evidence_auditor`, and `governance`.

### 1. AI Testing Organization (QA)
| Proposed Role Group | Mapped Existing Implementation | Status |
| :--- | :--- | :--- |
| **Principal QA Lead** | `qa-lead` (`QALeadAgent`) + `qa_subgraph.py` | Built & Runnable |
| **Application & Requirements Analyst** | `qa_discovery_node` (`qa_subgraph.py`) + `discovery.py` + `app_understanding.py` | Built (Subgraph/Service) |
| **Test Planning & Coverage** | `testing-agent` (`TestingAgent`) + `qa_plan_node` + `planner.py` | Built & Runnable |
| **Unit, Integration & API** | `api-actions` + `PytestAdapter` + `SchemathesisAdapter` (invoked in `qa_execute_node`) | Built (Adapter/Check) |
| **Browser, E2E & Mobile** | `ui-journeys` + `UiAdapter` (`Playwright`, `Browser Use`) — *Mobile not implemented* | Partial (Web/E2E Built) |
| **Regression, Mutation & Fuzz** | `SchemathesisAdapter` (OpenAPI fuzzing) + `governance/history.py` — *Mutation testing missing* | Partial |
| **Performance & Reliability** | `LocustAdapter` (invoked in `qa_execute_node`) | Built (Adapter) |
| **Test Oracle & Root Cause** | `failure-explainer` + `intelligence/reasoning.py` | Built (Job/Intelligence) |
| **Independent QA Auditor** | `master_evidence_auditor_node` + `master_collaboration_node` (`graph.py`) | Built (Graph Node) |

### 2. AI Security and Penetration Testing Organization
| Proposed Role Group | Mapped Existing Implementation | Status |
| :--- | :--- | :--- |
| **Principal Application Security Lead** | `security-lead` (`SecurityLeadAgent`) + `security_subgraph.py` | Built & Runnable |
| **SAST, SCA & Secrets** | `SecurityAdapter` (`Semgrep`, `Gitleaks`, `OSV-Scanner`) in `security_execute_node` | Built (Adapter) |
| **DAST & API Security** | `SecurityAdapter` (`OWASP ZAP` passive DAST) + `SchemathesisAdapter` | Built (Adapter) |
| **Cloud, Container & IaC** | `SecurityAdapter` (`Trivy` container/IaC) + `Hadolint` | Built (Adapter) |
| **Threat Modelling** | *No dedicated agent or node* (partial app context in `app_understanding.py`) | **Missing** |
| **Red Team Lead & Specialists** | *No autonomous red-team agent* (active pentest blocked without explicit authorization) | **Missing** |
| **Exploit Validation** | `reachability` (planned in `agents.py`) — no active exploit validation | **Missing / Planned** |
| **Blue Team & Defensive Validation** | `policy-engine` + `governance/policy_engine.py` + `remediation` (planned) | Partial (Policy Built) |
| **AI Application Security** | *No dedicated LLM/AI security scanner or agent* | **Missing** |
| **Independent Security Auditor** | `master_evidence_auditor_node` + `master_collaboration_node` | Built (Graph Node) |

### 3. AI DevOps, Deployment and SRE Organization
| Proposed Role Group | Mapped Existing Implementation | Status |
| :--- | :--- | :--- |
| **Principal DevOps Architect** | `devops-lead` (`DevOpsLeadAgent`) + `devops_subgraph.py` | Built & Runnable |
| **Requirements Discovery** | `devops_intake_node` + `sandbox/recipe.py` | Built (Subgraph/Service) |
| **Cloud, Infrastructure & Network** | *No cloud/IaC provisioning agent* (local Docker sandbox only) | **Missing** |
| **Kubernetes & Container** | `Docker Sandbox` (`sandbox/docker.py`) + `Hadolint` + `DeploymentAdapter` — *Kubernetes/Helm missing* | Partial (Container Built) |
| **CI/CD & Supply Chain** | `devops_intake_node` (`.github/workflows`) + `Trivy`/`OSV-Scanner` + `upgrade` (planned) | Partial |
| **Release & Deployment** | `deployments/` (`planner.py`, `execution.py`, `strategies.py`, `rollback.py`) + `ops` (planned) | Built (Deployment Ops) |

---

## 3. Missing Roles Summary

1. **QA:** Mobile Testing, Mutation Testing.
2. **Security:** Threat Modelling, Red Team Lead & Specialists, Exploit Validation (`reachability` planned), AI Application Security.
3. **DevOps:** Cloud Infrastructure & Network provisioning, Kubernetes orchestration (only Docker/Compose container readiness exists).

---

## 4. Existing APIs & Data Models to Reuse

### Backend REST APIs (`backend/app/api/`)
- `GET /api/v1/agent-command-center/overview` — Summary counts, 3 orgs, agent health, model providers, recent activity, 13 tools.
- `GET /api/v1/agents` & `GET /api/v1/agents/{agent_id}` — Agent metadata, `runnable`, `supported_tools`, `input_schema`.
- `GET /api/v1/agents/{agent_id}/config` & `PUT /api/v1/agents/{agent_id}/config` — Admin-only configuration (`enabled`, `provider_override`, `model_override`, `temperature`, `max_tokens`, `timeout_s`, `parameters`).
- `POST /api/v1/agents/{agent_id}/runs` — Idempotent run trigger (`Idempotency-Key`, `product_id`, `params`).
- `GET /api/v1/agent-runs` & `GET /api/v1/agents/{agent_id}/runs` — Filterable execution history.
- `GET /api/v1/agent-runs/{run_id}`, `GET /api/v1/agent-runs/{run_id}/tools`, `POST /api/v1/agent-runs/{run_id}/cancel` — Run details, tool call traces, cancellation.
- `GET /api/v1/tools` — Registered `ToolRegistry` tools.
- `GET /api/v1/assessments/{id}/workflow`, `GET /api/v1/assessments/{id}/events`, `/api/v1/workflow-approvals/...` — LangGraph workflow state and human approval audit trail.

### Database Models (`backend/app/models.py`)
- `AgentConfig`, `AgentRun`, `AgentToolCall`, `AgentEvalMetric`, `AgentWorkflowRun`, `WorkflowApproval`, `WorkflowApprovalEvent`, `AuditLog`, `Organization`.

---

## 5. Frontend Page Implementation Plan

1. **Agent Command Center (`/agent-command-center`) — Preserved**
2. **Organizations (`/organizations`) — *Page 2 (Implement First)***
   - Master Orchestrator coordination header + 3 Organization sections (`AI Testing Organization`, `AI Security and Penetration Testing Organization`, `AI DevOps, Deployment and SRE Organization`) mapping role groups to real backend agents, subgraph stages, connected tools, and live health/run counts.
3. **Agent Registry (`/agent-registry`) — *Page 3***
   - Filterable table/list of all 15 backend agents with execution type (`Runnable`, `Embedded`, `Planned`) and status badges.
4. **Agent Profile and Editor (`/agent-registry/:agentId`) — *Page 4***
   - Profile & governance rules, admin-only `AgentConfig` editor, assigned tools & model provider, configuration audit history, and agent runs.
5. **Agent Workflow (`/agent-workflow`) — *Page 5***
   - Clean visualization of the LangGraph Master Orchestrator pipeline and 3 organization subgraphs + live assessment workflow inspection.
6. **Execution History (`/execution-history`) — *Page 6***
   - Cross-agent `AgentRun` log with scrubbed input/output inspection, token/cost telemetry, `AgentToolCall` traces, and cancellation.

---

## 6. Genuine Backend Changes Required

1. **Unify `GET /api/v1/agents` with `AgentRegistry` (`backend/app/agents.py`):**
   - Update `agents.listing()` to iterate `AgentRegistry.list_all_definitions()` so all 15 agents (including `orchestrator-agent`, `qa-lead`, `security-lead`, `devops-lead`) are returned with `runnable` status alongside legacy entries.
2. **Optional Configuration History Endpoint (`GET /api/v1/agents/{agent_id}/history`):**
   - Read existing `AuditLog` entries for `agent.config` when building Page 4 (Agent Profile & Editor).

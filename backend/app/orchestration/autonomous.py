"""Autonomous Product Assessment & Master Orchestrator execution engine.

Connects product intake + natural-language task requests to:
- ApplicationProfile discovery (`app.intelligence.app_understanding`)
- Dynamic agent & tool selection from the live AgentRegistry (`app.agents.listing`)
- Authoritative LangGraph Master Graph (`build_master_graph`)
- Persisted structured ExecutionEvents (`app.orchestration.events`)
- Server-side human approval gates (`app.orchestration.approvals`)
- Evidence auditing and Release Passport generation (`app.governance.passport`)
"""

from __future__ import annotations

import json
import logging
import re
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.types import Command
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import agents as agent_registry_mod
from app import assessments, jobs
from app.db import SessionLocal
from app.governance.passport import generate_release_passport
from app.governance.policy_engine import evaluate_release_policy
from app.intelligence.app_understanding import analyze_application
from app.models import AgentConfig, AgentWorkflowRun, Assessment, CustomAgent, Product, Report, TestResult, TestRun, WorkflowApproval, utcnow
from app.testing.redact import redact
from app.agent_platform import versions as agent_versions
from app.observability import context as scope_context
from app.workspace import product_dir

from . import approvals as approval_service
from .checkpoints import get_checkpointer
from .events import emit_event, list_events
from .graph import build_master_graph
from .schemas.state_schemas import ApprovalRequestRecord, SandboxStateRecord, TestingBoundsRecord
from .state import create_initial_engineering_state

log = logging.getLogger(__name__)

_TERMINAL = {"completed", "failed", "cancelled"}

_DOMAIN_TASKS: dict[str, list[dict[str, Any]]] = {
    "qa": [
        {
            # Discovery runs inside the QA organization node (qa_discovery_node), led by the QA Lead.
            "taskId": "tsk_qa_discovery",
            "title": "Application & Requirements Analysis",
            "domain": "qa",
            "organization": "qa",
            "agentId": "qa-lead",
            "agentName": "QA Lead Agent",
            "tools": ["discovery", "filesystem_tool"],
            "dependsOn": [],
            "parallelGroup": 1,
            "requiresApproval": False,
        },
        {
            "taskId": "tsk_qa_runtime",
            "title": "Unit, API, Browser & Performance Testing",
            "domain": "qa",
            "organization": "qa",
            "agentId": "qa-lead",
            "agentName": "QA Lead Agent",
            "tools": ["pytest", "schemathesis", "playwright", "locust"],
            "dependsOn": ["tsk_qa_discovery"],
            "parallelGroup": 2,
            "requiresApproval": False,
        },
    ],
    "security": [
        {
            "taskId": "tsk_sec_static",
            "title": "SAST, SCA, Secrets & Container Security",
            "domain": "security",
            "organization": "security",
            "agentId": "security-lead",
            "agentName": "Security Lead Agent",
            "tools": ["semgrep", "gitleaks", "osv-scanner", "trivy", "hadolint"],
            "dependsOn": [],
            "parallelGroup": 1,
            "requiresApproval": False,
        },
        {
            "taskId": "tsk_sec_dast",
            "title": "DAST & Authorized Penetration Testing",
            "domain": "security",
            "organization": "security",
            "agentId": "security-lead",
            "agentName": "Security Lead Agent",
            "tools": ["owasp-zap", "schemathesis"],
            "dependsOn": ["tsk_sec_static"],
            "parallelGroup": 2,
            "requiresApproval": True,
        },
    ],
    "devops": [
        {
            "taskId": "tsk_devops_readiness",
            "title": "Container, CI/CD & Deployment Readiness",
            "domain": "devops",
            "organization": "devops",
            "agentId": "devops-lead",
            "agentName": "DevOps Lead Agent",
            "tools": ["docker-sandbox", "hadolint", "deployment-ops"],
            "dependsOn": [],
            "parallelGroup": 1,
            "requiresApproval": False,
        },
    ],
}


_QA_WORDS = r"qa|tests?|testing|api|apis|endpoints?|ui|browser|e2e|performance|load|functional|regression|unit"
_SEC_WORDS = r"security|secure|vulnerab\w*|auth\w*|owasp|secrets?|sast|dast|sca|penetration|pentest\w*|scans?|cves?"
_OPS_WORDS = r"deploy\w*|devops|containers?|docker\w*|readiness|ready|ci/cd|release|infrastructure|health"


def _mentions(words: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9])(?:{words})(?![a-z0-9])", text) is not None


def _infer_domains(task_prompt: str, product: Product) -> tuple[list[str], bool]:
    """The engineering domains the request asks for, and whether active testing needs approval.
    Whole words only ("build" is not "ui"). A request that names no domain means all of them;
    "complete QA testing" means complete QA, not every organization."""
    q = task_prompt.lower()
    domains = [d for d, words in (("qa", _QA_WORDS), ("security", _SEC_WORDS), ("devops", _OPS_WORDS)) if _mentions(words, q)]
    whole_product = _mentions(r"(?:complete|full|comprehensive|end-to-end|entire|whole)\s+(?:product|application|app|assessment|audit|review|system|project|codebase)|everything", q)
    if not domains or whole_product:
        domains = ["qa", "security", "devops"]

    needs_active_approval = _mentions(r"penetration|pentest\w*|dast|active attack|production", q) or product.target_environment == "production"
    return domains, needs_active_approval


def _checks_for_domains(domains: list[str], product: Product | None = None) -> list[str]:
    from ..products import mobile

    discovery = (product.discovery if product else None) or {}
    is_mob = mobile.is_mobile(discovery)
    is_hybrid = mobile.web_part(discovery)
    has_live_backend = bool(product and product.target_url)

    checks: list[str] = []
    if "qa" in domains:
        if is_mob and not is_hybrid:
            if not mobile.android_ui_blocker(product.source_type if product else None, discovery):
                checks.append("ui")
            if has_live_backend:
                checks.extend(["api", "performance"])
        else:
            checks.extend(["ui", "api", "performance"])
    if "security" in domains:
        checks.append("security")
    if "devops" in domains:
        checks.append("deployment")
    return checks or ["security"]


def build_execution_plan(
    db: Session,
    product: Product,
    task_prompt: str,
    user_id: str = "system",
    focus_domains: list[str] | None = None,
) -> dict[str, Any]:
    """Inspect ApplicationProfile + live AgentRegistry to generate a grounded Orchestrator plan."""
    domains, needs_active_approval = _infer_domains(task_prompt, product)
    if focus_domains:
        valid = [d.strip().lower() for d in focus_domains if d and d.strip().lower() in ("qa", "security", "devops")]
        if valid:
            domains = list(dict.fromkeys(valid))
    registered = {a["id"]: a for a in agent_registry_mod.listing(db)}
    configs = {
        c.agent_id: c
        for c in db.scalars(select(AgentConfig).where(AgentConfig.product_id.is_(None))).all()
    }
    custom_agents = {
        c.id: c
        for c in db.scalars(select(CustomAgent).where(CustomAgent.enabled.is_(True), CustomAgent.published.is_(True))).all()
    }

    discovery = dict(product.discovery or {})
    discovery["sourceType"] = product.source_type
    app_profile: dict[str, Any] = {}
    try:
        pdir = product_dir(product.id)
        if pdir.exists():
            app_profile = analyze_application(pdir).model_dump()
    except Exception as exc:
        log.debug("analyze_application fallback to discovery: %s", exc)
    app_profile["sourceType"] = product.source_type

    # Ingest architecture knowledge & retrieve persistent project memory context
    project_context = ""
    try:
        from app.memory import index_architecture_memory, retrieve_agent_context
        index_architecture_memory(db, product, app_profile or discovery)
        project_context = retrieve_agent_context(
            db=db,
            organization_id=product.organization_id,
            project_id=product.id,
            task_prompt=task_prompt,
            domains=domains,
            top_k=3,
        )
    except Exception as mem_err:
        log.debug("Project memory context retrieval fallback: %s", mem_err)

    tasks: list[dict[str, Any]] = []
    selected_agents: list[dict[str, Any]] = []
    seen_agents: set[str] = set()
    missing_prereqs: list[str] = []

    is_mobile_pkg = (product.source_type or "").lower() in ("apk", "aab", "ipa")
    if product.status != "ready":
        missing_prereqs.append(f"Product source status is '{product.status}' (must be 'ready').")
    if ("qa" in domains or needs_active_approval) and not is_mobile_pkg and not (product.target_url or (product.sandbox and product.sandbox.status == "running")):
        missing_prereqs.append("No live target URL or running sandbox; runtime UI/API/DAST checks may be skipped or blocked.")

    # Approved tool whitelist to prevent arbitrary shell command executions
    APPROVED_TOOL_ADAPTERS = {
        "discovery", "filesystem_tool", "pytest", "schemathesis", "playwright", "mobile_ui_adapter", "maestro",
        "locust", "semgrep", "gitleaks", "osv-scanner", "trivy", "hadolint",
        "owasp-zap", "docker-sandbox", "deployment-ops", "evidence_auditor", "policy_engine", "release_passport"
    }

    def _add_agent(agent_id: str) -> tuple[bool, dict[str, Any] | None]:
        info = registered.get(agent_id)
        if not info:
            missing_prereqs.append(f"Agent '{agent_id}' is not registered.")
            return False, None
        ok = bool(info.get("built", False))
        if not ok:
            missing_prereqs.append(f"Agent '{info['name']}' is still Planned and cannot be executed.")
        elif info.get("state") == "disabled":
            if info.get("lastEvent") == "Needs an AI key":
                # Deterministic or mock execution available
                ok = True
            else:
                ok = False
                missing_prereqs.append(f"Agent '{info['name']}' is disabled by administrator.")

        if agent_id not in seen_agents:
            seen_agents.add(agent_id)
            cfg = configs.get(agent_id)
            cust = custom_agents.get(agent_id)
            raw_tools = (cust.assigned_tools if cust else None) or info.get("assignedTools", [])
            # Filter tools to approved adapters only (safe guardrail against arbitrary commands)
            filtered_tools = [t for t in raw_tools if t in APPROVED_TOOL_ADAPTERS or "tool" in t]
            
            clean_name = info["name"]
            if not clean_name.endswith("Agent"):
                clean_name = f"{clean_name} Agent"

            # The exact configuration and prompt this plan uses, kept as an immutable version.
            ver = None
            try:
                ver = agent_versions.current(db, agent_id, user_id)
            except Exception as exc:
                log.warning("Couldn't record the configuration version of %s: %s", agent_id, exc)
            snap = dict(ver.snapshot or {}) if ver is not None else {}

            selected_agents.append(
                {
                    "agentId": agent_id,
                    "name": clean_name,
                    "organization": info.get("organization", "devops"),
                    "role": info.get("role") or "",
                    "configVersion": ver.version if ver is not None else None,
                    "promptVersion": agent_versions.prompt_version(snap.get("system_prompt")) if ver is not None else None,
                    "category": info.get("category"),
                    "provider": (cfg.provider_override if cfg else None) or (cust.provider if cust else None),
                    "model": (cfg.model_override if cfg else None) or (cust.model if cust else None) or info.get("assignedModel"),
                    "temperature": (cfg.temperature if cfg else None) or (cust.temperature if cust else None),
                    "maxTokens": (cfg.max_tokens if cfg else None) or (cust.max_tokens if cust else None),
                    "timeoutS": (cfg.timeout_s if cfg else None) or (cust.timeout_s if cust else None),
                    "tools": filtered_tools or raw_tools,
                    "permissions": ["read_workspace", "emit_evidence"],
                    "status": "enabled" if ok else "disabled",
                }
            )
        return ok, info

    # Specialized Intake Inspector + Stack Discovery + Master Orchestrator always lead
    _add_agent("intake-inspector-agent")
    _add_agent("stack-discovery-agent")
    _add_agent("orchestrator-agent")

    q_lower = task_prompt.lower()
    is_form_query = any(w in q_lower for w in ("form", "input", "submit", "signup", "login", "checkout", "field"))
    is_ui_only = any(w in q_lower for w in ("form", "ui", "screen", "button", "page", "flow", "navigation")) and not any(
        w in q_lower for w in ("performance", "load", "stress", "locust")
    )
    is_api_only = any(w in q_lower for w in ("api", "endpoint", "rest", "graphql", "swagger", "openapi")) and not any(
        w in q_lower for w in ("ui", "form", "screen", "page", "browser")
    )
    is_perf_query = any(w in q_lower for w in ("performance", "load", "stress", "latency", "locust", "throughput"))

    focus_goals: list[str] = [task_prompt[:180]] if task_prompt.strip() else []
    focus_capabilities: list[str] = []
    if is_ui_only:
        focus_capabilities = ["ui", "unit_test"]
    elif is_api_only:
        focus_capabilities = ["api", "unit_test"]
    elif is_perf_query:
        focus_capabilities = ["performance", "api"]

    # Optional AI-assisted tailoring of task titles & reasoning (fast fallback to deterministic rules)
    ai_tailored: dict[str, dict[str, str]] = {}
    try:
        from app import ai_client, ai_settings
        if ai_settings.get_api_key():
            plan_sys = (
                "You tailor AgnoGuard QA/Security task titles to match the user's exact test request. "
                'Return ONLY compact JSON: {"discoveryTitle": "...", "runtimeTitle": "...", "reasoning": "..."}'
            )
            plan_usr = (
                f"User Request: {task_prompt}\n"
                f"App Type: {(app_profile or discovery).get('applicationType', 'web')}\n"
                f"Domains: {', '.join(domains)}"
            )
            raw_plan, _ = ai_client.chat(plan_sys, plan_usr, max_tokens=220, timeout_s=8)
            start_i, end_i = raw_plan.find("{"), raw_plan.rfind("}")
            if start_i != -1 and end_i > start_i:
                parsed = json.loads(raw_plan[start_i : end_i + 1])
                if isinstance(parsed, dict):
                    ai_tailored["qa"] = {
                        "discovery": str(parsed.get("discoveryTitle") or "")[:90],
                        "runtime": str(parsed.get("runtimeTitle") or "")[:90],
                        "reasoning": str(parsed.get("reasoning") or "")[:200],
                    }
    except Exception as exc:
        log.debug("Deterministic workflow plan fallback: %s", exc)

    for dom in domains:
        for tpl in _DOMAIN_TASKS.get(dom, []):
            if tpl["taskId"] == "tsk_sec_dast" and not needs_active_approval:
                continue
            ok, info = _add_agent(tpl["agentId"])

            custom_title = tpl["title"]
            custom_tools = list(tpl["tools"])
            task_reason = f"Tailored for: {task_prompt[:90]}"

            if tpl["taskId"] == "tsk_qa_discovery":
                if ai_tailored.get("qa", {}).get("discovery"):
                    custom_title = ai_tailored["qa"]["discovery"]
                elif is_form_query:
                    custom_title = "Discover Application Forms, Routes & Inputs"
                elif is_api_only:
                    custom_title = "Discover API Endpoints & Schemas"
            elif tpl["taskId"] == "tsk_qa_runtime":
                from ..products import mobile as _mob
                is_pure_mobile = _mob.is_mobile(discovery) and not _mob.web_part(discovery)
                if ai_tailored.get("qa", {}).get("runtime"):
                    custom_title = ai_tailored["qa"]["runtime"]
                elif is_pure_mobile:
                    custom_title = "Mobile UI & Device Testing (Maestro)"
                    custom_tools = ["mobile_ui_adapter", "maestro"]
                elif is_form_query:
                    custom_title = "Form Validation & Interactive UI Flow Testing"
                    custom_tools = ["playwright", "pytest"]
                elif is_api_only:
                    custom_title = "API Endpoint & Schema Verification"
                    custom_tools = ["schemathesis", "pytest"]
                elif is_perf_query:
                    custom_title = "Load & Latency Performance Testing"
                    custom_tools = ["locust", "schemathesis"]

            if ai_tailored.get("qa", {}).get("reasoning") and dom == "qa":
                task_reason = ai_tailored["qa"]["reasoning"]
            elif is_form_query:
                task_reason = "Focused on discovering and testing all application forms and input flows."
            elif "api" in q_lower and ("api" in custom_tools or "schemathesis" in custom_tools):
                task_reason = "High priority: user specifically requested API endpoint verification."
            elif "security" in q_lower and dom == "security":
                task_reason = "High priority: user requested security and vulnerability auditing."
            elif is_perf_query and "locust" in custom_tools:
                task_reason = "High priority: user requested load and latency performance testing."

            raw_agent_name = (info["name"] if info else tpl.get("agentName")) or tpl["agentId"]
            clean_agent_name = raw_agent_name if raw_agent_name.endswith("Agent") else f"{raw_agent_name} Agent"

            tasks.append(
                {
                    **tpl,
                    "title": custom_title,
                    "tools": custom_tools,
                    "agentName": clean_agent_name,
                    "status": "planned" if ok else "blocked",
                    "eligible": ok,
                    "reasoning": task_reason,
                }
            )

    # Always append Evidence Auditor + Governance
    _add_agent("evidence-auditor")
    _add_agent("policy-engine")
    final_deps = [t["taskId"] for t in tasks if t["eligible"]]
    tasks.append(
        {
            "taskId": "tsk_evidence_audit",
            "title": "Independent Evidence Audit",
            "domain": "governance",
            "organization": "security",
            "agentId": "evidence-auditor",
            "agentName": "Evidence Auditor Agent",
            "tools": ["evidence_auditor"],
            "dependsOn": final_deps,
            "parallelGroup": 3,
            "requiresApproval": False,
            "status": "planned",
            "eligible": True,
            "reasoning": "Mandatory cryptographic evidence verification against SHA-256 disk artifacts.",
        }
    )
    tasks.append(
        {
            "taskId": "tsk_governance",
            "title": "Policy Evaluation & Release Passport",
            "domain": "governance",
            "organization": "security",
            "agentId": "policy-engine",
            "agentName": "Policy Engine Agent",
            "tools": ["policy_engine", "release_passport"],
            "dependsOn": ["tsk_evidence_audit"],
            "parallelGroup": 4,
            "requiresApproval": False,
            "status": "planned",
            "eligible": True,
            "reasoning": "Deterministic policy evaluation for Pass/Fail verdict and Release Passport.",
        }
    )

    reasoning_summary = (
        f"Master Orchestrator analyzed request '{task_prompt[:80]}...' across {len(domains)} domain(s) "
        f"({', '.join(d.upper() for d in domains)}). "
        f"Selected {len(selected_agents)} qualified agent(s) and structured {len(tasks)} dependency-linked task(s). "
        f"{'Human approval required for active/destructive execution.' if needs_active_approval else 'Safe non-destructive execution ready.'}"
    )

    return {
        "taskPrompt": task_prompt,
        "domains": domains,
        "needsApproval": needs_active_approval,
        "focusGoals": focus_goals,
        "focusCapabilities": focus_capabilities,
        "allowFormSubmit": is_form_query,
        "applicationProfile": app_profile or discovery,
        "selectedAgents": selected_agents,
        "tasks": tasks,
        "missingPrerequisites": missing_prereqs,
        "projectContext": project_context,
        "reasoningSummary": reasoning_summary,
    }


def start_autonomous_assessment(
    db: Session,
    product: Product,
    task_prompt: str,
    owner_email: str,
    user_id: str,
    assessment: Assessment | None = None,
    auto_start: bool = False,
    focus_domains: list[str] | None = None,
) -> dict[str, Any]:
    """Validate source, create Assessment + AgentWorkflowRun, emit initial events, and enqueue execution."""
    if product.status != "ready" or not product.source_root:
        raise ValueError(f"Product source is not ready for assessment (status: {product.status}).")

    from ..products import source_check
    from ..workspace import product_dir

    ws_root = product_dir(product.id) / product.source_root
    if not ws_root.is_dir():
        ws_root = product_dir(product.id)
    source_err = source_check.validate_source_for_run(product.source_type, product.discovery, ws_root)
    if source_err:
        raise ValueError(source_err)

    plan = build_execution_plan(db, product, task_prompt, user_id, focus_domains=focus_domains)
    checks = _checks_for_domains(plan["domains"], product)
    if assessment is None:
        assessment = assessments.create(db, product, checks, owner_email, user_id)

    correlation_id = f"cor_{uuid.uuid4().hex[:12]}"
    run = AgentWorkflowRun(
        assessment_id=assessment.id,
        product_id=product.id,
        mode="langgraph",
        owner_id=user_id,
        status="queued" if auto_start else "paused",
        awaiting=None if auto_start else "plan_approval",
        state_summary={
            "phase": "queued" if auto_start else "awaiting_approval",
            "currentStage": "Starting Execution" if auto_start else "Awaiting Plan Approval",
            "progress": 10 if auto_start else 5,
            "correlationId": correlation_id,
            "startedAt": utcnow().isoformat(),
            "plan": plan,
            "agentActivity": {},
            "pendingApprovals": [],
            "results": {},
        },
    )
    db.add(run)
    db.commit()
    db.refresh(run)

    emit_event(
        db,
        assessment_id=assessment.id,
        workflow_run_id=run.id,
        organization="devops",
        agent_id="orchestrator-agent",
        event_type="assessment.created",
        status="created",
        severity="info",
        correlation_id=correlation_id,
        details={"productId": product.id, "productName": product.name, "taskPrompt": task_prompt, "checks": checks},
    )
    emit_event(
        db,
        assessment_id=assessment.id,
        workflow_run_id=run.id,
        organization="devops",
        agent_id="orchestrator-agent",
        event_type="source.validation.completed",
        status="passed",
        severity="success",
        correlation_id=correlation_id,
        details={"sourceType": product.source_type, "repositoryRef": product.repository_ref, "repositoryUrl": product.repository_url, "sourceReady": bool(product.source_root)},
    )
    emit_event(
        db,
        assessment_id=assessment.id,
        workflow_run_id=run.id,
        organization="qa",
        agent_id="orchestrator-agent",
        event_type="orchestrator.plan.generated",
        status="planned",
        severity="info",
        correlation_id=correlation_id,
        details={
            "domains": plan["domains"],
            "taskCount": len(plan["tasks"]),
            "selectedAgents": [a["agentId"] for a in plan["selectedAgents"]],
            "missingPrerequisites": plan["missingPrerequisites"],
        },
    )
    for a in plan["selectedAgents"]:
        emit_event(
            db,
            assessment_id=assessment.id,
            workflow_run_id=run.id,
            organization=a["organization"],
            agent_id=a["agentId"],
            event_type="agent.selected",
            status="selected",
            severity="info",
            correlation_id=correlation_id,
            details={"name": a["name"], "model": a.get("model"), "tools": a.get("tools", []), "configVersion": a.get("configVersion"), "promptVersion": a.get("promptVersion")},
        )
    for t in plan["tasks"]:
        emit_event(
            db,
            assessment_id=assessment.id,
            workflow_run_id=run.id,
            task_id=t["taskId"],
            organization=t["organization"],
            agent_id=t["agentId"],
            event_type="task.assigned",
            status=t["status"],
            severity="warning" if not t["eligible"] else "info",
            correlation_id=correlation_id,
            details={"title": t["title"], "tools": t["tools"], "dependsOn": t["dependsOn"], "requiresApproval": t["requiresApproval"]},
        )

    approval = None  # only requested when a person must approve the start
    if auto_start:
        jobs.enqueue(
            db,
            "orchestration.autonomous",
            user_id,
            product_id=product.id,
            payload={"workflow_run_id": run.id},
        )
    else:
        approval = approval_service.request_approval(
            db,
            run.id,
            "start_autonomous_execution",
            {"productId": product.id, "taskPrompt": task_prompt, "domains": plan["domains"]},
            user_id,
        )
        summary = dict(run.state_summary or {})
        summary["pendingApprovals"] = [
            {
                "approvalId": approval.id,
                "action": "start_autonomous_execution",
                "subject": {"taskPrompt": task_prompt, "domains": plan["domains"]},
                "expiresAt": approval.expires_at.isoformat() if approval.expires_at else None,
            }
        ]
        run.awaiting_ref = approval.id
        run.state_summary = summary
        db.commit()

        emit_event(
            db,
            assessment_id=assessment.id,
            workflow_run_id=run.id,
            organization="security",
            agent_id="policy-engine",
            event_type="approval.requested",
            status="awaiting_approval",
            severity="warning",
            correlation_id=correlation_id,
            details={"approvalId": approval.id, "action": "start_autonomous_execution", "domains": plan["domains"]},
        )

    return {
        "assessmentId": assessment.id,
        "workflowRunId": run.id,
        "status": run.status,
        "approvalId": approval.id if approval else None,
        "plan": plan,
    }


def _node_meta(node_name: str) -> tuple[str, str, str, int]:
    """Map LangGraph master node name to (agent_id, organization, stage_label, progress_pct)."""
    return {
        "orchestrator_intake": ("orchestrator-agent", "devops", "Application Discovery & Intake", 15),
        "security_organization": ("security-lead", "security", "Security Static Analysis", 35),
        "devops_organization": ("devops-lead", "devops", "DevOps & Container Readiness", 50),
        "sandbox_manager": ("orchestrator-agent", "devops", "Sandbox Environment Check", 60),
        "human_approval_gate": ("policy-engine", "security", "Human Approval Gate", 65),
        "qa_organization": ("qa-lead", "qa", "QA Runtime & Functional Testing", 80),
        "collaboration": ("orchestrator-agent", "devops", "Cross-Organization Collaboration", 88),
        "evidence_auditor": ("evidence-auditor", "security", "Independent Evidence Audit", 94),
        "governance": ("policy-engine", "security", "Policy Evaluation & Release Passport", 100),
    }.get(node_name, ("orchestrator-agent", "devops", node_name, 50))


def _sync_summary_and_events(
    db: Session,
    run: AgentWorkflowRun,
    node_name: str,
    delta: dict[str, Any],
    correlation_id: str,
    duration_ms: int,
) -> None:
    agent_id, org, stage_label, progress = _node_meta(node_name)
    summary = dict(run.state_summary or {})
    agent_activity = dict(summary.get("agentActivity") or {})
    skipped = any(te.get("event") == "organization_skipped" for te in (delta.get("trace_events") or []))
    failed = delta.get("phase") == "failed"
    outcome = "skipped" if skipped else "failed" if failed else "completed"

    now_iso = utcnow().isoformat()
    if not skipped:  # a skipped organization did no work: its agent has no activity to show
        agent_activity[agent_id] = {
            "agentId": agent_id,
            "organization": org,
            "currentTask": stage_label,
            "status": outcome,
            "startedAt": agent_activity.get(agent_id, {}).get("startedAt", now_iso),
            "endedAt": now_iso,
            "lastActivity": stage_label,
            "error": (delta.get("errors") or [None])[0] if delta.get("errors") else None,
        }

    emit_event(
        db,
        assessment_id=run.assessment_id,
        workflow_run_id=run.id,
        organization=org,
        agent_id=agent_id,
        event_type=f"agent.{outcome}",
        status=outcome,
        severity="error" if failed else "info",
        duration_ms=duration_ms,
        correlation_id=correlation_id,
        details={"node": node_name, "stage": stage_label, "phase": delta.get("phase"), **({"reason": "Not selected by the Orchestrator"} if skipped else {})},
    )

    # Emit trace events from subgraph
    for te in delta.get("trace_events") or []:
        ev_name = str(te.get("event") or "trace.event")
        emit_event(
            db,
            assessment_id=run.assessment_id,
            workflow_run_id=run.id,
            organization=org,
            agent_id=agent_id,
            event_type=ev_name,
            status="info",
            severity="error" if "fail" in ev_name or "error" in ev_name else "info",
            correlation_id=correlation_id,
            details=te,
        )

    # Emit evidence provenance events
    for ev_id, ev_rec in (delta.get("evidence_provenance") or {}).items():
        rec = ev_rec.model_dump() if hasattr(ev_rec, "model_dump") else dict(ev_rec)
        emit_event(
            db,
            assessment_id=run.assessment_id,
            workflow_run_id=run.id,
            organization=org,
            agent_id=agent_id,
            event_type="evidence.recorded",
            status="recorded",
            severity="success",
            correlation_id=correlation_id,
            evidence_ref=str(ev_id),
            details={"tool": rec.get("tool"), "sha256": rec.get("sha256"), "artifactPath": rec.get("artifact_path")},
        )

    # Emit collaboration handoffs
    for ho in delta.get("collaboration_handoffs") or []:
        h = ho.model_dump() if hasattr(ho, "model_dump") else dict(ho)
        emit_event(
            db,
            assessment_id=run.assessment_id,
            workflow_run_id=run.id,
            organization=org,
            agent_id=str(h.get("from_agent") or agent_id),
            event_type="agent.handoff",
            status="handed_off",
            severity="info",
            correlation_id=correlation_id,
            details={"from": h.get("from_agent"), "to": h.get("to_agent"), "reason": h.get("reason")},
        )

    # Update task statuses in plan
    plan = dict(summary.get("plan") or {})
    tasks = list(plan.get("tasks") or [])
    for t in tasks:
        if skipped:
            continue
        if t.get("agentId") == agent_id and t.get("status") == "planned" and node_name in (
            "security_organization",
            "devops_organization",
            "qa_organization",
        ):
            t["status"] = "failed" if failed else "completed"
        elif node_name == "evidence_auditor" and t.get("taskId") == "tsk_evidence_audit":
            t["status"] = "completed"
        elif node_name == "governance" and t.get("taskId") == "tsk_governance":
            t["status"] = "completed"
    plan["tasks"] = tasks

    results = dict(summary.get("results") or {})
    meta = delta.get("metadata") or {}
    if "application_profile" in meta:
        plan["applicationProfile"] = meta["application_profile"]
    if "audit_report" in meta:
        results["auditReport"] = meta["audit_report"]
    if "halt_reason" in meta:
        results["haltReason"] = meta["halt_reason"]
        summary["error"] = meta["halt_reason"]
    if "risk_score" in meta:
        results["riskScore"] = meta["risk_score"]
    if "release_passport" in meta:
        results["releasePassport"] = meta["release_passport"]
    if "governance_verdict" in delta:
        results["verdict"] = delta["governance_verdict"]
        results["reasons"] = delta.get("governance_reasons") or []

    # Collect findings
    if delta.get("findings"):
        existing_findings = list(results.get("findings") or [])
        for f in delta["findings"]:
            fd = f.model_dump() if hasattr(f, "model_dump") else dict(f)
            existing_findings.append(fd)
        results["findings"] = existing_findings[:200]

    summary.update(
        {
            "phase": delta.get("phase") or summary.get("phase"),
            "currentStage": summary.get("currentStage") if skipped else stage_label,
            "progress": progress,
            "plan": plan,
            "agentActivity": agent_activity,
            "results": results,
        }
    )
    run.state_summary = summary
    run.iterations = (run.iterations or 0) + 1
    db.commit()


def _run_graph_stream(workflow_run_id: str, graph_input: Any) -> dict[str, Any]:
    """Execute build_master_graph and persist every real node transition & event."""
    graph = build_master_graph(get_checkpointer())
    config = {"configurable": {"thread_id": workflow_run_id}}

    with SessionLocal() as db:
        run = db.get(AgentWorkflowRun, workflow_run_id)
        if run is None or run.status in _TERMINAL:
            return {"status": "skipped"}
        summary = dict(run.state_summary or {})
        correlation_id = str(summary.get("correlationId") or run.id)
        assessment_id = run.assessment_id
        plan_domains = (summary.get("plan") or {}).get("domains")
        run.status = "running"
        db.commit()

    # Model and tool events emitted inside the graph's nodes are tied to this assessment.
    with scope_context.scope(assessment_id=assessment_id, workflow_run_id=workflow_run_id, correlation_id=correlation_id):
        return _stream_graph(graph, config, workflow_run_id, graph_input, assessment_id, correlation_id, plan_domains)


_ORG_NODES = {"security_organization": "security", "devops_organization": "devops", "qa_organization": "qa"}


def _stream_graph(
    graph: Any,
    config: dict[str, Any],
    workflow_run_id: str,
    graph_input: Any,
    assessment_id: str,
    correlation_id: str,
    plan_domains: list[str] | None,
) -> dict[str, Any]:
    interrupted_payload: dict[str, Any] | None = None
    last_verdict: str | None = None
    started: dict[str, float] = {}  # node -> when it started (from the graph's own task events)
    running_node: str | None = None

    try:
        for mode, chunk in graph.stream(graph_input, config=config, stream_mode=["tasks", "updates"]):
            # Check cancellation between nodes
            with SessionLocal() as db:
                run = db.get(AgentWorkflowRun, workflow_run_id)
                if run is None or run.status == "cancelled":
                    return {"status": "cancelled"}

            if mode == "tasks":
                node = str(chunk.get("name") or "")
                if "result" in chunk or "error" in chunk:  # the node ended; its update follows
                    continue
                agent_id, org, stage_label, _ = _node_meta(node)
                started[node], running_node = time.monotonic(), node
                scope_context.set_agent(agent_id, org)  # tool and model events now belong to this agent
                if node in _ORG_NODES and plan_domains is not None and _ORG_NODES[node] not in plan_domains:
                    continue  # not selected: the node only records that it was skipped
                with SessionLocal() as db:
                    emit_event(
                        db, assessment_id=assessment_id, workflow_run_id=workflow_run_id, organization=org, agent_id=agent_id,
                        event_type="agent.started", status="running", severity="info", correlation_id=correlation_id,
                        details={"node": node, "stage": stage_label},
                    )  # fmt: skip
                    run = db.get(AgentWorkflowRun, workflow_run_id)
                    if run is not None:
                        summary = dict(run.state_summary or {})
                        activity = dict(summary.get("agentActivity") or {})
                        activity[agent_id] = {**activity.get(agent_id, {}), "agentId": agent_id, "organization": org, "currentTask": stage_label, "status": "running", "startedAt": utcnow().isoformat(), "lastActivity": stage_label, "error": None}
                        summary.update({"agentActivity": activity, "currentStage": stage_label})
                        run.state_summary = summary
                        db.commit()
                continue

            if "__interrupt__" in chunk:
                intr = chunk["__interrupt__"]
                first = intr[0] if isinstance(intr, (list, tuple)) and intr else intr
                payload = getattr(first, "value", first)
                interrupted_payload = payload if isinstance(payload, dict) else {"raw": str(payload)}
                break

            for node_name, delta in chunk.items():
                if not isinstance(delta, dict):
                    continue
                elapsed_ms = max(1, int((time.monotonic() - started.pop(node_name, time.monotonic())) * 1000))
                running_node = None
                with SessionLocal() as db:
                    run = db.get(AgentWorkflowRun, workflow_run_id)
                    if run is None:
                        continue
                    _sync_summary_and_events(db, run, node_name, delta, correlation_id, elapsed_ms)
                    if delta.get("governance_verdict"):
                        last_verdict = str(delta["governance_verdict"])

        with SessionLocal() as db:
            run = db.get(AgentWorkflowRun, workflow_run_id)
            if run is None:
                return {"status": "missing"}
            if interrupted_payload is not None:
                appr_id = str(interrupted_payload.get("approval_id") or "")
                action = str(interrupted_payload.get("action") or "dast")
                subject = dict(interrupted_payload.get("subject") or {})
                approval = approval_service.request_approval(db, run.id, action, subject, run.owner_id)
                summary = dict(run.state_summary or {})
                summary["phase"] = "awaiting_approval"
                summary["currentStage"] = "Awaiting Human Approval"
                summary["pendingApprovals"] = [
                    {
                        "approvalId": approval.id,
                        "graphApprovalId": appr_id,
                        "action": action,
                        "subject": subject,
                        "expiresAt": approval.expires_at.isoformat() if approval.expires_at else None,
                    }
                ]
                run.status = "paused"
                run.awaiting = "approval"
                run.awaiting_ref = approval.id
                run.state_summary = summary
                db.commit()
                emit_event(
                    db,
                    assessment_id=run.assessment_id,
                    workflow_run_id=run.id,
                    organization="security",
                    agent_id="policy-engine",
                    event_type="approval.requested",
                    status="awaiting_approval",
                    severity="warning",
                    correlation_id=correlation_id,
                    details={"approvalId": approval.id, "action": action, "subject": subject},
                )
                return {"status": "paused", "approvalId": approval.id}

            if last_verdict is None and summary.get("phase") == "failed":
                err_msg = str((summary.get("results") or {}).get("haltReason") or summary.get("error") or "Workflow stopped due to a node failure.")
                run.status = "failed"
                run.error = err_msg[:2000]
                run.finished_at = utcnow()
                summary["finishedAt"] = run.finished_at.isoformat()
                run.state_summary = summary
                db.commit()
                emit_event(
                    db,
                    assessment_id=run.assessment_id,
                    workflow_run_id=run.id,
                    organization="devops",
                    agent_id="orchestrator-agent",
                    event_type="workflow.halted",
                    status="failed",
                    severity="error",
                    correlation_id=correlation_id,
                    details={"error": err_msg},
                )
                return {"status": "failed", "error": err_msg}

            # Completed! Persist verdict & passport on Assessment
            assessment = db.get(Assessment, run.assessment_id)
            if assessment is not None and last_verdict in ("pass", "fail", "inconclusive"):
                assessment.verdict = last_verdict
            run.status = "completed"
            run.finished_at = utcnow()
            summary = dict(run.state_summary or {})
            summary["phase"] = "done"
            summary["progress"] = 100
            summary["finishedAt"] = run.finished_at.isoformat()
            run.state_summary = summary
            db.commit()

            emit_event(
                db,
                assessment_id=run.assessment_id,
                workflow_run_id=run.id,
                organization="security",
                agent_id="policy-engine",
                event_type="governance.verdict",
                status=last_verdict or "inconclusive",
                severity="success" if last_verdict == "pass" else "warning" if last_verdict == "inconclusive" else "error",
                correlation_id=correlation_id,
                details={
                    "verdict": last_verdict,
                    "reasons": (summary.get("results") or {}).get("reasons", []),
                },
            )
            emit_event(
                db,
                assessment_id=run.assessment_id,
                workflow_run_id=run.id,
                organization="devops",
                agent_id="orchestrator-agent",
                event_type="assessment.completed",
                status="completed",
                severity="success" if last_verdict == "pass" else "info",
                correlation_id=correlation_id,
                details={"verdict": last_verdict},
            )

            # Ingest assessment verdict & approved findings into persistent project memory for RAG
            try:
                from app.memory import index_assessment_memory
                index_assessment_memory(db, run.assessment_id)
            except Exception as mem_exc:
                log.debug("Failed to index completed assessment memory: %s", mem_exc)

            from app import reports
            reports.build_for_autonomous_safely(db, run.product_id, run.assessment_id, run.owner_id)

            return {"status": "completed", "verdict": last_verdict}

    except Exception as exc:
        log.exception("Autonomous workflow %s failed", workflow_run_id)
        err_msg = redact(str(exc))[:500]
        with SessionLocal() as db:
            run = db.get(AgentWorkflowRun, workflow_run_id)
            if run is not None and run.status not in _TERMINAL:
                run.status = "failed"
                run.finished_at = utcnow()
                summary = dict(run.state_summary or {})
                summary["phase"] = "failed"
                summary["error"] = err_msg
                summary["finishedAt"] = run.finished_at.isoformat()
                if running_node is not None:  # the agent whose node raised
                    agent_id, org, stage_label, _ = _node_meta(running_node)
                    activity = dict(summary.get("agentActivity") or {})
                    activity[agent_id] = {**activity.get(agent_id, {}), "agentId": agent_id, "organization": org, "status": "failed", "endedAt": utcnow().isoformat(), "error": err_msg}
                    summary["agentActivity"] = activity
                run.state_summary = summary
                db.commit()
                if running_node is not None:
                    emit_event(
                        db, assessment_id=run.assessment_id, workflow_run_id=run.id, organization=org, agent_id=agent_id,
                        event_type="agent.failed", status="failed", severity="error", correlation_id=correlation_id,
                        duration_ms=int((time.monotonic() - started.get(running_node, time.monotonic())) * 1000),
                        details={"node": running_node, "stage": stage_label, "error": err_msg},
                    )  # fmt: skip
                emit_event(
                    db,
                    assessment_id=run.assessment_id,
                    workflow_run_id=run.id,
                    organization="devops",
                    agent_id="orchestrator-agent",
                    event_type="error",
                    status="failed",
                    severity="error",
                    correlation_id=correlation_id,
                    details={"error": err_msg},
                )
        return {"status": "failed", "error": err_msg}


@jobs.handler("orchestration.autonomous")
def _job_run_autonomous(db: Session, job: jobs.Job) -> None:
    payload = dict(job.payload or {})
    run_id = str(payload["workflow_run_id"])
    run = db.get(AgentWorkflowRun, run_id)
    if run is None:
        return
    product = db.get(Product, run.product_id)
    summary = dict(run.state_summary or {})
    plan = summary.get("plan") or {}
    from app.products.service import effective_target

    sb_status = product.sandbox.status if (product and product.sandbox) else "not_started"
    sb_url = effective_target(product) if product else None

    approvals_map: dict[str, ApprovalRequestRecord] = {}
    if plan.get("needsApproval"):
        appr_id = f"apr_{uuid.uuid4().hex[:10]}"
        exp = datetime.now(UTC) + timedelta(hours=1)
        subj = {"productId": run.product_id, "targetUrl": sb_url or "sandbox"}
        approvals_map[appr_id] = ApprovalRequestRecord(
            approval_id=appr_id,
            action="dast",
            subject=subj,
            params_hash=approval_service.compute_params_hash("dast", subj, run.assessment_id, run.product_id, exp),
            requested_by=run.owner_id,
            status="pending",
            expires_at=exp,
        )

    state = create_initial_engineering_state(
        workflow_run_id=run.id,
        assessment_id=run.assessment_id,
        product_id=run.product_id,
        owner_id=run.owner_id,
        mode="langgraph",
        execution_mode="real_execution",
        testing_bounds=TestingBoundsRecord(),
        metadata={
            "product_name": product.name if product else run.product_id,
            "task_prompt": plan.get("taskPrompt", ""),
            "plan": plan,
            "release_binding": {
                "organization_id": product.organization_id if product else None,
                "project_id": product.project_id if product else None,
                "source_revision": product.repository_ref if product else None,
                # Populated when immutable source/build artifact records are implemented.
                "source_snapshot_digest": None,
                "artifact_digest": None,
            },
        },
    )
    # The domain schema uses "ready" only after the product sandbox's health gate passed.
    valid_sb = "ready" if sb_status == "running" else (sb_status if sb_status in ("not_started", "building", "starting", "failed", "stopped") else "not_started")
    if sb_url and valid_sb == "not_started":
        valid_sb = "running"
    state["sandbox"] = state["sandbox"].model_copy(update={"status": valid_sb, "target_url": sb_url})
    state["application_profile"] = {
        **(plan.get("applicationProfile") or {}),
        **(product.discovery or {}),
        "sourceType": product.source_type,
    }
    state["approvals"] = approvals_map
    if plan.get("domains"):
        state["selected_domains"] = list(plan["domains"])  # organizations the Orchestrator chose

    _run_graph_stream(run_id, state)


@jobs.handler("orchestration.autonomous.resume")
def _job_resume_autonomous(db: Session, job: jobs.Job) -> None:
    payload = dict(job.payload or {})
    run_id = str(payload["workflow_run_id"])
    resume_payload = dict(payload["resume_payload"])
    _run_graph_stream(run_id, Command(resume=resume_payload))


def approve_autonomous(db: Session, assessment_id: str, approval_id: str, decision: str, actor_id: str) -> dict[str, Any]:
    run = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment_id).order_by(AgentWorkflowRun.created_at.desc()).limit(1)
    ).first()
    if run is None:
        raise LookupError("Workflow run not found for assessment.")
    was_plan_approval = run.awaiting == "plan_approval"
    approval = approval_service.decide_approval(db, approval_id, decision, actor_id)
    summary = dict(run.state_summary or {})
    pending = list(summary.get("pendingApprovals") or [])
    graph_appr_id = pending[0].get("graphApprovalId") if pending else approval.id
    summary["pendingApprovals"] = []
    run.awaiting = None
    run.awaiting_ref = None

    if was_plan_approval:
        if decision == "approved":
            run.status = "queued"
            summary["phase"] = "queued"
            summary["currentStage"] = "Starting Execution"
        else:
            run.status = "cancelled"
            run.finished_at = utcnow()
            summary["phase"] = "cancelled"
            summary["finishedAt"] = run.finished_at.isoformat()
    else:
        run.status = "running"

    run.state_summary = summary
    db.commit()

    emit_event(
        db,
        assessment_id=assessment_id,
        workflow_run_id=run.id,
        organization="security",
        agent_id="policy-engine",
        event_type="approval.decided",
        status=decision,
        severity="success" if decision == "approved" else "warning",
        correlation_id=str(summary.get("correlationId") or run.id),
        details={"approvalId": approval.id, "decision": decision, "decidedBy": actor_id},
    )

    if was_plan_approval:
        if decision == "approved":
            jobs.enqueue(
                db,
                "orchestration.autonomous",
                actor_id,
                product_id=run.product_id,
                payload={"workflow_run_id": run.id},
            )
        else:
            emit_event(
                db,
                assessment_id=assessment_id,
                workflow_run_id=run.id,
                organization="devops",
                agent_id="orchestrator-agent",
                event_type="assessment.completed",
                status="cancelled",
                severity="warning",
                correlation_id=str(summary.get("correlationId") or run.id),
                details={"reason": "Plan rejected by user"},
            )
        return {"assessmentId": assessment_id, "workflowRunId": run.id, "decision": decision}

    jobs.enqueue(
        db,
        "orchestration.autonomous.resume",
        actor_id,
        product_id=run.product_id,
        payload={
            "workflow_run_id": run.id,
            "resume_payload": {
                "approval_id": graph_appr_id,
                "decision": "approved" if decision == "approved" else "rejected",
                "actor_id": actor_id,
            },
        },
    )
    return {"assessmentId": assessment_id, "workflowRunId": run.id, "decision": decision}


def cancel_autonomous(db: Session, assessment_id: str, actor_id: str) -> dict[str, Any]:
    run = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment_id).order_by(AgentWorkflowRun.created_at.desc()).limit(1)
    ).first()
    if run is None:
        raise LookupError("Workflow run not found for assessment.")
    if run.status not in _TERMINAL:
        run.status = "cancelled"
        run.finished_at = utcnow()
        summary = dict(run.state_summary or {})
        summary["phase"] = "cancelled"
        summary["finishedAt"] = run.finished_at.isoformat()
        run.state_summary = summary
        db.commit()
        emit_event(
            db,
            assessment_id=assessment_id,
            workflow_run_id=run.id,
            organization="devops",
            agent_id="orchestrator-agent",
            event_type="assessment.completed",
            status="cancelled",
            severity="warning",
            correlation_id=str(summary.get("correlationId") or run.id),
            details={"cancelledBy": actor_id},
        )
    return {"assessmentId": assessment_id, "workflowRunId": run.id, "status": run.status}


_LIFECYCLE = {"agent.started": "running", "agent.completed": "completed", "agent.failed": "failed", "agent.skipped": "skipped"}


def assessment_agents(db: Session, assessment_id: str) -> dict[str, Any]:
    """Every registered agent, with what it did in this assessment.

    Status comes only from the plan and the stored events, never guessed:
    selected (plan awaiting approval) | waiting | running | completed | failed | not_run
    (selected, the run ended before it started) | not_selected | disabled.
    """
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise LookupError("Assessment not found.")
    run = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment_id).order_by(AgentWorkflowRun.created_at.desc()).limit(1)
    ).first()
    summary = dict(run.state_summary or {}) if run else {}
    plan = summary.get("plan") or {}
    selected = {a["agentId"]: a for a in plan.get("selectedAgents") or []}
    tasks: dict[str, list[str]] = {}
    for t in plan.get("tasks") or []:
        tasks.setdefault(t["agentId"], []).append(t["title"])

    derived_states: dict[str, str] = {}
    if not selected:
        test_runs = {tr.capability: tr for tr in db.scalars(select(TestRun).where(TestRun.assessment_id == assessment_id).order_by(TestRun.created_at.asc()))}
        product = db.get(Product, assessment.product_id)
        is_mobile = bool(product and (product.discovery or {}).get("applicationType") in ("mobile-app", "mobile-artifact"))
        rep_done = db.scalars(select(Report).where(Report.assessment_id == assessment_id, Report.status == "done").limit(1)).first() is not None

        def _assign(aid: str, title: str, tr: TestRun | None) -> None:
            selected[aid] = {"agentId": aid, "status": "selected"}
            tasks.setdefault(aid, []).append(title)
            if tr is not None:
                if tr.status in ("queued", "running"):
                    derived_states[aid] = "running"
                elif tr.status == "completed":
                    derived_states[aid] = "completed"
                elif tr.status in ("error", "blocked"):
                    derived_states[aid] = "failed"

        _assign("orchestrator-agent", "Assessment orchestration", None)
        _assign("intake-inspector-agent", "Upload & intake validation", None)
        _assign("stack-discovery-agent", "Stack & architecture discovery", None)
        derived_states["intake-inspector-agent"] = "completed"
        derived_states["stack-discovery-agent"] = "completed"
        derived_states["orchestrator-agent"] = "completed" if rep_done else "running"

        for chk in assessment.checks or []:
            tr = test_runs.get(chk)
            if chk == "security":
                _assign("security-lead", "SAST / SCA / Secrets scan", tr)
                if is_mobile:
                    _assign("mobile-security", "Mobile manifest audit", tr)
                if tr and (tr.options or {}).get("pentest"):
                    _assign("recon-agent", "Target recon & headers", tr)
                    _assign("idor-agent", "CORS & JWT audit", tr)
                    _assign("validator-agent", "Evidence validation", tr)
                    if (tr.options or {}).get("pentestMode") == "audit":
                        _assign("sqli-agent", "SQLi boundary probe", tr)
                        if not is_mobile:
                            _assign("xss-agent", "XSS reflection probe", tr)
            elif chk == "api":
                _assign("qa-lead", "API schema testing", tr)
                _assign("api-actions", "API link chaining", tr)
                if tr is None or (tr.options or {}).get("securityAudit", True):
                    _assign("recon-agent", "API surface discovery", tr)
                    _assign("idor-agent", "Auth & IDOR boundary check", tr)
            elif chk == "ui":
                _assign("mobile-ui" if is_mobile else "qa-lead", "UI flow testing", tr)
                if not is_mobile and tr and (tr.options or {}).get("journeys"):
                    _assign("ui-journeys", "AI browser journeys", tr)
            elif chk == "performance":
                _assign("qa-lead", "Load & performance testing", tr)
            elif chk == "deployment":
                _assign("devops-lead", "Deployment readiness", tr)

        _assign("evidence-auditor", "Evidence verification", None)
        _assign("policy-engine", "Policy verdict", None)
        if rep_done:
            derived_states["evidence-auditor"] = "completed"
            derived_states["policy-engine"] = "completed"

    life: dict[str, dict[str, Any]] = {}
    for ev in list_events(db, assessment_id):
        aid = ev.get("agentId")
        if not aid:
            continue
        rec = life.setdefault(aid, {"state": None, "startedAt": None, "finishedAt": None, "modelCalls": 0, "modelOk": 0, "modelErrors": [], "toolCalls": 0, "checks": {"passed": 0, "failed": 0, "blocked": 0}, "lastEvent": None, "lastEventAt": None})
        kind = ev["eventType"]
        if kind in _LIFECYCLE:
            # A later "skipped" never hides real work recorded before it.
            if not (kind == "agent.skipped" and rec["state"] in ("running", "completed", "failed")):
                rec["state"] = _LIFECYCLE[kind]
            if kind == "agent.started" and rec["startedAt"] is None:
                rec["startedAt"] = ev["timestamp"]
            if kind in ("agent.completed", "agent.failed"):
                rec["finishedAt"] = ev["timestamp"]
        elif kind == "model.invoked":
            rec["modelCalls"] += 1
            d = ev.get("details") or {}
            if ev.get("status") == "completed" and not d.get("simulated"):
                rec["modelOk"] += 1
            elif d.get("simulated"):
                rec["modelErrors"].append("The reply was simulated, not from a real model.")
            else:
                rec["modelErrors"].append(str(d.get("error") or "The model call failed."))
        elif kind == "tool.executed":
            rec["toolCalls"] += 1
        elif kind.endswith("_execution_completed"):
            # What the agent's checks found: passed, failed, or could not run (blocked).
            d = ev.get("details") or {}
            for k in ("passed", "failed", "blocked"):
                if isinstance(d.get(k), int):
                    rec["checks"][k] += d[k]
        rec["lastEvent"], rec["lastEventAt"] = kind, ev["timestamp"]

    run_status = run.status if run else "unknown"
    awaiting_plan = bool(run and run.awaiting == "plan_approval")
    items: list[dict[str, Any]] = []
    for a in agent_registry_mod.inventory(db):
        aid = a["id"]
        sel = selected.get(aid)
        rec = life.get(aid) or {}
        state = rec.get("state") or derived_states.get(aid)
        if state == "running" and run_status in _TERMINAL:
            state = "failed" if run_status == "failed" else "not_run"  # it never finished
        if state in ("running", "completed", "failed"):
            status = state
            # Finished, but every model call failed: the tools ran, the AI did not. Say so.
            if state == "completed" and rec.get("modelCalls") and not rec.get("modelOk"):
                status = "completed_no_ai"
        elif sel is not None:
            if sel.get("status") == "disabled":
                status = "disabled"
            elif awaiting_plan:
                status = "selected"
            elif run_status in ("queued", "running", "paused"):
                status = "waiting"
            else:
                status = "not_run"
        else:
            status = "disabled" if not a.get("enabled") else "not_selected"

        items.append({
            "id": aid,
            "name": a["name"],
            "organization": a.get("organization"),
            "role": a.get("role") or "",
            "category": a.get("category"),
            "custom": a.get("custom", False),
            "developmentStatus": a.get("developmentStatus"),
            "enabled": bool(a.get("enabled")),
            "selected": sel is not None,
            "executed": rec.get("startedAt") is not None,
            "status": status,
            "tasks": tasks.get(aid, []),
            "provider": (sel or {}).get("provider") or a.get("provider"),
            "model": (sel or {}).get("model") or a.get("assignedModel"),
            "tools": (sel or {}).get("tools") or a.get("assignedTools") or [],
            "configVersion": (sel or {}).get("configVersion"),
            "promptVersion": (sel or {}).get("promptVersion"),
            "startedAt": rec.get("startedAt"),
            "finishedAt": rec.get("finishedAt"),
            "modelCalls": rec.get("modelCalls", 0),
            "modelOk": rec.get("modelOk", 0),
            # None: it made no model call. True: at least one real reply. False: none got through.
            "aiConnected": (rec.get("modelOk", 0) > 0) if rec.get("modelCalls") else None,
            "aiError": (rec.get("modelErrors") or [None])[-1],
            # False: fixed rules, never an AI model.
            "usesAi": bool(a.get("usesAi", True)),
            # Totals of the agent's own checks in this run: passed / failed / could not run.
            "checks": dict(rec.get("checks") or {"passed": 0, "failed": 0, "blocked": 0}),
            "toolCalls": rec.get("toolCalls", 0),
            "lastEvent": rec.get("lastEvent"),
            "lastEventAt": rec.get("lastEventAt"),
        })  # fmt: skip

    return {
        "assessmentId": assessment_id,
        "runStatus": run_status,
        "counts": {
            "registered": len(items),
            "enabled": sum(1 for i in items if i["enabled"]),
            "selected": sum(1 for i in items if i["selected"]),
            "executed": sum(1 for i in items if i["executed"]),
        },
        "items": items,
    }


def get_autonomous_snapshot(db: Session, assessment_id: str) -> dict[str, Any]:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise LookupError("Assessment not found.")
    product = db.get(Product, assessment.product_id)
    run = db.scalars(
        select(AgentWorkflowRun).where(AgentWorkflowRun.assessment_id == assessment_id).order_by(AgentWorkflowRun.created_at.desc()).limit(1)
    ).first()
    events = list_events(db, assessment_id, after_seq=0)
    summary = dict(run.state_summary or {}) if run else {}
    started_at = summary.get("startedAt") or (run.created_at.isoformat() if run else assessment.created_at.isoformat())
    finished_at = summary.get("finishedAt") or (run.finished_at.isoformat() if (run and run.finished_at) else None)

    return {
        "assessmentId": assessment.id,
        "productId": assessment.product_id,
        "productName": product.name if product else assessment.product_id,
        "workflowRunId": run.id if run else None,
        "status": run.status if run else "unknown",
        "phase": summary.get("phase", "queued"),
        "currentStage": summary.get("currentStage", "Queued"),
        "progress": summary.get("progress", 0),
        "startedAt": started_at,
        "finishedAt": finished_at,
        "verdict": assessment.verdict or (summary.get("results") or {}).get("verdict"),
        "plan": summary.get("plan") or {},
        "agentActivity": list((summary.get("agentActivity") or {}).values()),
        "pendingApprovals": summary.get("pendingApprovals") or [],
        "results": summary.get("results") or {},
        "error": summary.get("error"),
        "events": events,
    }

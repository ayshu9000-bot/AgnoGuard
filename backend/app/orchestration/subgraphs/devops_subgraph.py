"""AI DevOps / Operations Organization Subgraph.

Responsibilities:
1. Analyze application deployment requirements, Dockerfiles, and Compose configurations.
2. Validate Dockerfile syntax with Hadolint and check container readiness.
3. Assess operational health: health endpoints, environment configuration, pinned dependencies.
4. Execute deployment readiness checks using DeploymentAdapter.
5. Identify infrastructure and operational risks, returning deployment recommendations.
6. Record evidence provenance with SHA-256 and agent execution history.
"""

import hashlib
import logging
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph

from ...config import settings
from ...products.source_check import source_type_of
from ...testing import evidence
from ...testing.adapters.base import RunContext
from ...testing.adapters.deployment_adapter import DeploymentAdapter, DeploymentOptions
from ..events import record_tool
from ..schemas.agent_contracts import DevOpsLeadAnalysisOutput
from ..schemas.state_schemas import (
    AgentExecutionRecord,
    CheckOutcome,
    CheckStateRecord,
    CheckStatus,
    EvidenceProvenanceRecord,
    FindingRecord,
    SeverityLevel,
)
from ..state import EngineeringState

log = logging.getLogger(__name__)


def _compute_fingerprint(source: str, title: str, location: str = "") -> str:
    raw = f"{source}:{title}:{location}".lower()
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _resolve_product_root(product_id: str) -> Path | None:
    try:
        from ...workspace import product_dir
        pdir = product_dir(product_id)
        if pdir.is_dir():
            return pdir
    except Exception:
        pass
    return None


def devops_intake_node(state: EngineeringState) -> dict[str, Any]:
    """Discovers deployment files: Dockerfile, Compose, CI workflows, and configs."""
    product_id = state.get("product_id", "")
    root = _resolve_product_root(product_id)
    
    dockerfiles: list[str] = []
    compose_files: list[str] = []
    ci_workflows: list[str] = []
    
    if root and root.is_dir():
        dockerfiles = [str(p.relative_to(root)) for p in root.glob("**/Dockerfile*") if ".venv" not in p.parts][:5]
        compose_files = [str(p.relative_to(root)) for p in root.glob("**/docker-compose*.yml") if ".venv" not in p.parts][:5]
        ci_workflows = [str(p.relative_to(root)) for p in (root / ".github" / "workflows").glob("*.yml")] if (root / ".github" / "workflows").is_dir() else []

    event = {
        "event": "devops_intake_completed",
        "dockerfiles_count": len(dockerfiles),
        "compose_files_count": len(compose_files),
        "ci_workflows_count": len(ci_workflows),
        "timestamp": datetime.now(UTC).isoformat(),
    }
    
    return {
        "trace_events": [event],
        "metadata": {
            "devops_dockerfiles": dockerfiles,
            "devops_compose_files": compose_files,
            "devops_ci_workflows": ci_workflows,
        },
    }


def devops_plan_node(state: EngineeringState) -> dict[str, Any]:
    """Plans Dockerfile linting, source readiness, and health probe checks."""
    meta = state.get("metadata", {})
    dockerfiles = meta.get("devops_dockerfiles", [])
    
    planned_checks: dict[str, CheckStateRecord] = {}
    
    # 1. Dockerfile lint check
    if dockerfiles:
        cid_lint = f"chk_devops_dockerfile_{uuid.uuid4().hex[:8]}"
        planned_checks[cid_lint] = CheckStateRecord(
            check_execution_id=cid_lint,
            capability="deployment",
            subgraph="devops",
            status="planned",
            outcome="not-run",
            detail=f"Hadolint validation for Dockerfiles: {', '.join(dockerfiles)}",
        )
        
    # 2. Source readiness check (always planned)
    cid_src = f"chk_devops_readiness_{uuid.uuid4().hex[:8]}"
    planned_checks[cid_src] = CheckStateRecord(
        check_execution_id=cid_src,
        capability="deployment",
        subgraph="devops",
        status="planned",
        outcome="not-run",
        detail="Source deployment readiness (dockerignore, pinned deps, CI, README)",
    )
    
    # 3. Health probe check
    cid_health = f"chk_devops_health_{uuid.uuid4().hex[:8]}"
    planned_checks[cid_health] = CheckStateRecord(
        check_execution_id=cid_health,
        capability="deployment",
        subgraph="devops",
        status="planned",
        outcome="not-run",
        detail="Application health probe discovery and validation",
    )

    return {
        "check_states": planned_checks,
        "trace_events": [
            {
                "event": "devops_plan_generated",
                "planned_checks_count": len(planned_checks),
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
    }


def devops_execute_node(state: EngineeringState) -> dict[str, Any]:
    """Executes deployment readiness checks and Hadolint linting."""
    exec_id = f"exec_devops_lead_{uuid.uuid4().hex[:8]}"
    started_at = datetime.now(UTC)
    
    product_id = state.get("product_id", "")
    workflow_run_id = state.get("workflow_run_id", "")
    root = _resolve_product_root(product_id)
    sandbox = state.get("sandbox")
    meta = state.get("metadata", {})
    check_states = state.get("check_states", {})
    
    devops_checks = [c for c in check_states.values() if c.subgraph == "devops" and c.status == "planned"]
    
    updated_checks: dict[str, CheckStateRecord] = {}
    new_findings: list[FindingRecord] = []
    new_provenance: dict[str, EvidenceProvenanceRecord] = {}
    
    target_url = sandbox.target_url if (sandbox and sandbox.target_url) else ""
    sandbox_ready = sandbox is not None and sandbox.status in ("ready", "running") and bool(target_url)
    
    dockerfiles = meta.get("devops_dockerfiles", [])
    app_profile = dict(state.get("application_profile") or {})
    discovery_dict = {
        **app_profile,
        "containerFiles": dockerfiles,
    }
    
    tool_run_id = f"run_{uuid.uuid4().hex[:12]}"
    work_dir = Path(tempfile.mkdtemp(prefix="devops_run_"))
    
    opts = DeploymentOptions(
        dockerfile_lint=bool(dockerfiles),
    )
    
    ctx = RunContext(
        run_id=tool_run_id,
        target_url=target_url,
        options=opts.model_dump(by_alias=True),
        work_dir=work_dir,
        product_root=root,
        discovery=discovery_dict,
        should_cancel=lambda: False,
        product_id=product_id,
        source_type=source_type_of(product_id),
        target_kind="sandbox" if sandbox_ready else "live",
    )

    try:
        adapter = DeploymentAdapter()
        outcome = record_tool(adapter.tool, lambda: adapter.run(ctx))
        
        # Categorize results
        has_blockers = False
        blockers_list: list[str] = []
        detected_health_endpoint = "/health"
        
        for res in outcome.results:
            if res.status in ("failed", "error"):
                sev: SeverityLevel = "high" if res.severity == "high" else "medium"
                if sev == "high":
                    has_blockers = True
                    blockers_list.append(res.name)
                    
                f_id = f"fnd_devops_{uuid.uuid4().hex[:8]}"
                new_findings.append(
                    FindingRecord(
                        finding_id=f_id,
                        source="deployment",
                        severity=sev,
                        title=res.name[:200],
                        description=(res.description or res.error or "Deployment check gap")[:2000],
                        fingerprint=_compute_fingerprint("deployment", res.name, res.description or ""),
                        location={"check": res.name, "code": res.code},
                    )
                )

        # Update check records
        for chk in devops_checks:
            cid = chk.check_execution_id
            
            # Health check depends on sandbox
            if "health" in chk.detail.lower() and not sandbox_ready:
                updated_checks[cid] = CheckStateRecord(
                    check_execution_id=cid,
                    capability="deployment",
                    subgraph="devops",
                    status="blocked",
                    outcome="not-run",
                    detail=f"Health probe check skipped: sandbox not ready (status: {sandbox.status if sandbox else 'none'}).",
                    completed_at=datetime.now(UTC),
                )
                continue
                
            check_outcome: CheckOutcome = "not-passed" if any(f.severity in ("critical", "high") for f in new_findings) else "passed"
            check_status: CheckStatus = "done"
            
            updated_checks[cid] = CheckStateRecord(
                check_execution_id=cid,
                capability="deployment",
                subgraph="devops",
                status=check_status,
                outcome=check_outcome,
                run_id=tool_run_id,
                detail=f"Deployment check completed: {outcome.detail or 'Evaluated'}",
                completed_at=datetime.now(UTC),
            )

        # Link the artifact to the deployment readiness check.
        linked_check = devops_checks[0] if devops_checks else None
        for art in outcome.artifacts:
            art_name = art.get("name", "report.json")
            art_sha = art.get("sha256")
            art_bytes = art.get("bytes", 0)
            art_id = f"art_devops_{uuid.uuid4().hex[:10]}"
            
            if art_sha and len(art_sha) == 64:
                new_provenance[art_id] = EvidenceProvenanceRecord(
                    artifact_id=art_id,
                    source_agent="devops_organization",
                    source_check_id=linked_check.check_execution_id if linked_check else None,
                    sha256=art_sha,
                    size_bytes=art_bytes,
                    content_type="application/json" if art_name.endswith(".json") else "text/plain",
                    storage_path=str(evidence.run_dir(tool_run_id) / art_name),
                    metadata={"capabilities": ["deployment"], "tool": outcome.tool, "filename": art_name},
                )

    except Exception as exc:
        log.exception("Deployment adapter execution failed")
        for chk in devops_checks:
            cid = chk.check_execution_id
            updated_checks[cid] = CheckStateRecord(
                check_execution_id=cid,
                capability="deployment",
                subgraph="devops",
                status="failed",
                outcome="not-passed",
                completed_at=datetime.now(UTC),
                error=str(exc)[:500],
                detail=f"DevOps check error: {str(exc)[:200]}",
            )
        has_blockers = True
        blockers_list.append(str(exc)[:100])

    passed_cnt = sum(1 for c in updated_checks.values() if c.outcome == "passed")
    failed_cnt = sum(1 for c in updated_checks.values() if c.outcome == "not-passed")
    blocked_cnt = sum(1 for c in updated_checks.values() if c.status == "blocked")
    
    agent_record = AgentExecutionRecord(
        execution_id=exec_id,
        agent_id="devops_lead",
        subgraph="devops",
        lifecycle_status="completed",
        started_at=started_at,
        completed_at=datetime.now(UTC),
        metrics={
            "checks_executed": len(updated_checks),
            "passed": passed_cnt,
            "failed": failed_cnt,
            "blocked": blocked_cnt,
            "blockers_count": len(blockers_list),
        },
    )

    devops_output = DevOpsLeadAnalysisOutput(
        summary=f"DevOps Organization assessed readiness: {passed_cnt} passed, {failed_cnt} failed, {blocked_cnt} blocked. {len(blockers_list)} blocker(s) identified.",
        sandbox_required=True,
        health_check_endpoint=detected_health_endpoint,
        readiness_probes=["GET /health", "GET /"],
        deployment_safe=(not has_blockers and failed_cnt == 0),
        deployment_blockers=blockers_list,
    )

    devops_diag_report = None
    try:
        from ...intelligence.reasoning import diagnose_devops_health
        devops_diag = diagnose_devops_health(
            dockerfile_issues=[f.title for f in new_findings if "docker" in f.title.lower() or "hadolint" in f.title.lower()],
            readiness_details=blockers_list,
            run_id=workflow_run_id,
        )
        devops_diag_report = devops_diag.model_dump()
    except Exception as exc:
        log.warning("DevOps health diagnostic failed: %s", exc)

    return {
        "check_states": updated_checks,
        "findings": new_findings,
        "evidence_provenance": new_provenance,
        "agent_executions": {exec_id: agent_record},
        "metadata": {
            "devops_lead_output": devops_output.model_dump(),
            "devops_diagnostic_report": devops_diag_report,
        },
        "trace_events": [
            {
                "event": "devops_execution_completed",
                "execution_id": exec_id,
                "deployment_safe": devops_output.deployment_safe,
                "blockers": blockers_list,
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
    }


def build_devops_subgraph() -> Any:
    """Builds and compiles the DevOps Organization Subgraph on EngineeringState."""
    workflow = StateGraph(EngineeringState)
    
    workflow.add_node("devops_intake", devops_intake_node)
    workflow.add_node("devops_plan", devops_plan_node)
    workflow.add_node("devops_execute", devops_execute_node)
    
    workflow.add_edge(START, "devops_intake")
    workflow.add_edge("devops_intake", "devops_plan")
    workflow.add_edge("devops_plan", "devops_execute")
    workflow.add_edge("devops_execute", END)
    
    return workflow.compile()

"""AI Testing / QA Organization Subgraph.

Responsibilities:
1. Application structure analysis and test target discovery.
2. Structured test planning across pytest, Schemathesis, Locust, and Playwright.
3. Enforcing sandbox readiness prerequisites for runtime tests (differentiating test failure from infra failure).
4. Real tool execution applying strict traffic limits from EngineeringState.testing_bounds.
5. Normalizing results into CheckStateRecord, FindingRecord, and EvidenceProvenanceRecord.
6. Returning validated QALeadAnalysisOutput and preserving agent execution history.
"""

import hashlib
import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from langgraph.graph import END, START, StateGraph

from ...config import settings
from ...products.source_check import discovery_of, source_type_of
from ...testing import evidence
from ...testing import resources
from ...testing import service as testing_service
from ...testing.adapters.base import AdapterOutcome, RunContext
from ...testing.adapters.locust_adapter import LocustAdapter
from ...testing.adapters.pytest_adapter import PytestAdapter
from ...testing.adapters.schemathesis_adapter import SchemathesisAdapter
from ...testing.adapters.ui_adapter import UiAdapter
from ..events import record_tool
from ..schemas.agent_contracts import QALeadAnalysisOutput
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


# ── QA Subgraph Helper Functions ──────────────────────────────────────────────


def _compute_fingerprint(source: str, title: str, location: str = "") -> str:
    """Computes deterministic hash for finding deduplication."""
    raw = f"{source}:{title}:{location}".lower()
    return hashlib.sha256(raw.encode()).hexdigest()[:32]


def _resolve_product_root(product_id: str) -> Path | None:
    """Finds product source root on disk."""
    try:
        from ...workspace import product_dir
        pdir = product_dir(product_id)
        if pdir.is_dir():
            return pdir
    except Exception:
        pass
    return None


# ── Subgraph Nodes ────────────────────────────────────────────────────────────


def qa_discovery_node(state: EngineeringState) -> dict[str, Any]:
    """Inspects application repository and discovers viable test targets."""
    product_id = state.get("product_id", "")
    root = _resolve_product_root(product_id)
    
    discovered_capabilities = ["unit_test"]
    has_openapi = False
    openapi_path = None
    
    if root and root.is_dir():
        # Look for openapi specs
        spec_candidates = list(root.glob("**/openapi.json")) + list(root.glob("**/swagger.json")) + list(root.glob("**/openapi.yaml"))
        if spec_candidates:
            has_openapi = True
            openapi_path = str(spec_candidates[0].relative_to(root))
            discovered_capabilities.append("api")
            discovered_capabilities.append("performance")
            
        # Look for web frontend / HTML files
        html_files = list(root.glob("**/*.html"))
        if html_files:
            discovered_capabilities.append("ui")

    event = {
        "event": "qa_discovery_completed",
        "discovered_capabilities": discovered_capabilities,
        "has_openapi": has_openapi,
        "openapi_path": openapi_path,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    
    return {
        "trace_events": [event],
        "metadata": {
            "qa_discovered_capabilities": discovered_capabilities,
            "qa_has_openapi": has_openapi,
            "qa_openapi_path": openapi_path,
        },
    }


def qa_plan_node(state: EngineeringState) -> dict[str, Any]:
    """Generates structured test plan items and initializes CheckStateRecords."""
    meta = state.get("metadata", {})
    discovered = meta.get("qa_discovered_capabilities", ["unit_test"])
    
    planned_checks: dict[str, CheckStateRecord] = {}
    
    for cap in discovered:
        exec_id = f"chk_qa_{cap}_{uuid.uuid4().hex[:8]}"
        planned_checks[exec_id] = CheckStateRecord(
            check_execution_id=exec_id,
            capability=cap,
            subgraph="qa",
            status="planned",
            outcome="not-run",
            needs_approval=False,
            detail=f"Planned {cap} execution by QA Organization",
        )
        
    return {
        "check_states": planned_checks,
        "trace_events": [
            {
                "event": "qa_plan_generated",
                "planned_checks_count": len(planned_checks),
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
    }


def qa_execute_node(state: EngineeringState) -> dict[str, Any]:
    """Executes planned QA tests using real adapters with sandbox health pre-checks."""
    exec_id = f"exec_qa_lead_{uuid.uuid4().hex[:8]}"
    started_at = datetime.now(UTC)
    
    product_id = state.get("product_id", "")
    workflow_run_id = state.get("workflow_run_id", "")
    root = _resolve_product_root(product_id)
    sandbox = state.get("sandbox")
    testing_bounds = state.get("testing_bounds")
    check_states = state.get("check_states", {})
    
    # Filter planned QA checks
    qa_checks = [c for c in check_states.values() if c.subgraph == "qa" and c.status == "planned"]
    
    updated_checks: dict[str, CheckStateRecord] = {}
    new_findings: list[FindingRecord] = []
    new_provenance: dict[str, EvidenceProvenanceRecord] = {}
    
    # Check sandbox or Live URL readiness for web runtime tests (mobile UI runs on Android Emulator, no web sandbox needed)
    # "application_profile" is not an EngineeringState key, so LangGraph drops it from the state:
    # read the intake's profile from metadata, and the source type from the stored product.
    metadata = state.get("metadata") or {}
    app_profile = dict(
        state.get("application_profile")
        or metadata.get("application_profile")
        or (metadata.get("plan") or {}).get("applicationProfile")
        or {}
    )
    try:
        stored_source_type, stored_discovery = source_type_of(product_id), discovery_of(product_id)
    except Exception as exc:  # database unreachable: fall back to the profile
        log.warning("Could not read the stored analysis of product %s: %s", product_id, exc)
        stored_source_type, stored_discovery = "", {}
    source_type = str(stored_source_type or app_profile.get("sourceType") or "").lower()
    app_profile = {**app_profile, **stored_discovery}  # what the product analysis found (frameworks, hybrid parts)
    from app.products import mobile
    is_hybrid = mobile.web_part(app_profile)
    app_type = str(app_profile.get("applicationType") or "").lower()
    is_mobile = source_type in ("apk", "aab", "ipa") or app_type in ("mobile-app", "mobile-artifact")

    target_url = sandbox.target_url if (sandbox and sandbox.target_url) else ""
    sandbox_ready = sandbox is not None and sandbox.status in ("ready", "running") and bool(target_url)
    
    def execute(chk: CheckStateRecord, target_url: str) -> None:
        cid = chk.check_execution_id
        cap = chk.capability
        
        # Web runtime tests require a healthy sandbox or Live URL; mobile UI runs on Android Emulator
        is_runtime = cap in ("api", "performance", "ui")
        # A hybrid app's UI is tested in the browser too, so it needs the web sandbox like any web app.
        needs_web_sandbox = is_runtime and not (is_mobile and not is_hybrid and cap == "ui")
        if needs_web_sandbox and not sandbox_ready:
            infra_reason = (
                f"Infrastructure blocker: sandbox not ready (status: {sandbox.status if sandbox else 'none'}). "
                "Runtime tests cannot proceed without a healthy environment."
            )
            updated_checks[cid] = CheckStateRecord(
                check_execution_id=cid,
                capability=cap,
                subgraph="qa",
                status="blocked",
                outcome="not-run",
                detail=infra_reason,
                completed_at=datetime.now(UTC),
                error=infra_reason,
            )
            return
            
        # Prepare execution run context
        tool_run_id = f"run_{uuid.uuid4().hex[:12]}"
        work_dir = Path(tempfile.mkdtemp(prefix=f"qa_{cap}_"))
        
        # Build options adhering to bounds
        max_rps = testing_bounds.max_rps if testing_bounds else 20
        max_concurrency = testing_bounds.max_concurrency if testing_bounds else 10
        max_duration = testing_bounds.max_duration_seconds if testing_bounds else 60
        
        plan = state.get("execution_plan") or {}
        focus_goals = [str(g) for g in (plan.get("focusGoals") or []) if g][:5]
        allow_form_submit = bool(plan.get("allowFormSubmit"))

        options: dict[str, Any] = {
            "rate_per_second": min(max_rps, 20),
            "max_seconds": min(max_duration, 60),
            "users": min(max_concurrency, 10),
            "duration_seconds": min(max_duration, 60),
            "max_pages": 5,
            "source_type": source_type,
            "goals": focus_goals,
            "allow_form_submit": allow_form_submit,
            "journeys": True,
        }
        
        if cap == "ui":  # opening the screens of a single-page app by clicking needs more time than an API check
            options["max_seconds"] = max(options["max_seconds"], 120)

        # A full-stack sandbox: API and load tests go to the backend, not the frontend.
        if cap in ("api", "performance"):
            target_url = testing_service.backend_target(product_id, target_url)

        ctx = RunContext(
            run_id=tool_run_id,
            target_url=target_url,
            options=options,
            work_dir=work_dir,
            product_root=root,
            # The adapters choose mobile or web tooling from this.
            discovery={**app_profile, "sourceType": source_type},
            should_cancel=lambda: False,
            product_id=product_id,
            source_type=source_type,
            target_kind="sandbox",
            **testing_service.agent_run_context(product_id, cap, target_url),
        )
        
        try:
            # Dispatch to tool adapter
            if cap == "unit_test":
                adapter = PytestAdapter()
            elif cap == "api":
                adapter = SchemathesisAdapter()
            elif cap == "performance":
                adapter = LocustAdapter()
            elif cap == "ui":
                adapter = UiAdapter()
            else:
                return

            def run_in_turn():
                try:
                    with resources.run_slot(cap, ctx.progress, ctx.should_cancel):
                        return adapter.run(ctx)
                except resources.NotEnoughMemory as exc:  # the check did not run: never a pass
                    return AdapterOutcome(status="blocked", tool=getattr(adapter, "tool", cap), tool_version="0", detail=str(exc)[:480])

            outcome = record_tool(getattr(adapter, "tool", cap), run_in_turn, capability=cap)

            # Map outcome to CheckOutcome
            has_failures = any(r.status == "failed" for r in outcome.results)
            has_errors = outcome.status == "error" or any(r.status == "error" for r in outcome.results)
            
            check_outcome: CheckOutcome = "not-passed" if (has_failures or has_errors) else "passed"
            check_status: CheckStatus = "failed" if has_errors else "done"
            # A check that could not run is never a pass.
            could_not_run = outcome.status in ("blocked", "cancelled") or any(r.status == "blocked" for r in outcome.results)
            if could_not_run and not (has_failures or has_errors):
                check_outcome, check_status = "not-run", "blocked"
            if outcome.status == "needs-input":
                # The app asked for a sign-in or code. Not a pass, not a failure: it waits for the owner on a real
                # run (product page), and the saved browser state lets it continue from where it stopped.
                parked = testing_service.park_for_input(workflow_run_id, product_id, tool_run_id, cap, target_url, options, outcome)
                check_outcome, check_status = "not-run", "waiting" if parked else "blocked"
                outcome.detail = f"Waiting for your input: {outcome.detail}" if parked else outcome.detail
            
            updated_checks[cid] = CheckStateRecord(
                check_execution_id=cid,
                capability=cap,
                subgraph="qa",
                status=check_status,
                outcome=check_outcome,
                run_id=tool_run_id,
                detail=outcome.detail or f"{cap} execution {outcome.status}",
                completed_at=datetime.now(UTC),
            )
            
            # Transform failed results into FindingRecords
            for res in outcome.results:
                if res.status in ("failed", "error"):
                    sev: SeverityLevel = "high" if res.severity == "high" else "medium"
                    f_id = f"fnd_qa_{cap}_{uuid.uuid4().hex[:8]}"
                    new_findings.append(
                        FindingRecord(
                            finding_id=f_id,
                            source=cap,
                            severity=sev,
                            title=res.name[:200],
                            description=(res.description or res.error or "Test check assertion failed")[:2000],
                            fingerprint=_compute_fingerprint(cap, res.name, res.description or ""),
                            location={"capability": cap, "test_name": res.name},
                        )
                    )
                    
            # Record Evidence Provenance
            for art in outcome.artifacts:
                art_name = art.get("name", "artifact.json")
                art_sha = art.get("sha256")
                art_bytes = art.get("bytes", 0)
                art_id = f"art_qa_{uuid.uuid4().hex[:10]}"
                
                if art_sha and len(art_sha) == 64:
                    new_provenance[art_id] = EvidenceProvenanceRecord(
                        artifact_id=art_id,
                        source_agent="qa_organization",
                        source_check_id=cid,
                        sha256=art_sha,
                        size_bytes=art_bytes,
                        content_type="application/json" if art_name.endswith(".json") else "text/plain",
                        storage_path=str(evidence.run_dir(tool_run_id) / art_name),
                        metadata={"capability": cap, "tool": outcome.tool, "filename": art_name},
                    )

        except Exception as exc:
            log.exception("QA tool execution failed for %s", cap)
            updated_checks[cid] = CheckStateRecord(
                check_execution_id=cid,
                capability=cap,
                subgraph="qa",
                status="failed",
                outcome="not-passed",
                completed_at=datetime.now(UTC),
                error=str(exc)[:500],
                detail=f"Execution error: {str(exc)[:200]}",
            )

    # Every planned check runs at the same time; each has its own run id and work folder.
    if qa_checks:
        with ThreadPoolExecutor(max_workers=len(qa_checks), thread_name_prefix="agnoguard-qa") as pool:
            # copy_context: events from each thread still belong to this assessment
            for done in [pool.submit(contextvars.copy_context().run, execute, chk, target_url) for chk in qa_checks]:
                done.result()

    # QA Lead analysis summary
    passed_cnt = sum(1 for c in updated_checks.values() if c.outcome == "passed")
    failed_cnt = sum(1 for c in updated_checks.values() if c.outcome == "not-passed")
    blocked_cnt = sum(1 for c in updated_checks.values() if c.status == "blocked")
    
    qa_failure_analyses = []
    if failed_cnt > 0:
        try:
            from ...intelligence.reasoning import analyze_qa_failure
            for c in updated_checks.values():
                if c.outcome == "not-passed":
                    diag = analyze_qa_failure(c.detail or "", test_name=c.capability, run_id=workflow_run_id)
                    qa_failure_analyses.append(diag.model_dump())
        except Exception as exc:
            log.warning("QA failure diagnosis skipped: %s", exc)

    agent_record = AgentExecutionRecord(
        execution_id=exec_id,
        agent_id="qa_lead",
        subgraph="qa",
        lifecycle_status="completed",
        started_at=started_at,
        completed_at=datetime.now(UTC),
        metrics={
            "checks_executed": len(updated_checks),
            "passed": passed_cnt,
            "failed": failed_cnt,
            "blocked": blocked_cnt,
            "findings_count": len(new_findings),
        },
    )
    
    qa_output = QALeadAnalysisOutput(
        summary=f"QA Organization evaluated {len(updated_checks)} checks ({passed_cnt} passed, {failed_cnt} failed, {blocked_cnt} blocked).",
        planned_checks=list(updated_checks.values()),
        recommended_tools=[c.capability for c in updated_checks.values()],
        risk_assessment="critical" if any(f.severity == "critical" for f in new_findings) else ("high" if failed_cnt > 0 else "low"),
        notes=[c.detail for c in updated_checks.values() if c.detail],
    )
    
    return {
        "check_states": updated_checks,
        "findings": new_findings,
        "evidence_provenance": new_provenance,
        "agent_executions": {exec_id: agent_record},
        "metadata": {
            "qa_lead_output": qa_output.model_dump(),
            "qa_failure_analyses": qa_failure_analyses,
        },
        "trace_events": [
            {
                "event": "qa_execution_completed",
                "execution_id": exec_id,
                "passed": passed_cnt,
                "failed": failed_cnt,
                "blocked": blocked_cnt,
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
    }


# ── Subgraph Builder ──────────────────────────────────────────────────────────


def build_qa_subgraph() -> Any:
    """Builds and compiles the QA Organization Subgraph on EngineeringState."""
    workflow = StateGraph(EngineeringState)
    
    workflow.add_node("qa_discovery", qa_discovery_node)
    workflow.add_node("qa_plan", qa_plan_node)
    workflow.add_node("qa_execute", qa_execute_node)
    
    workflow.add_edge(START, "qa_discovery")
    workflow.add_edge("qa_discovery", "qa_plan")
    workflow.add_edge("qa_plan", "qa_execute")
    workflow.add_edge("qa_execute", END)
    
    return workflow.compile()

"""AI Security / Penetration Testing Organization Subgraph.

Responsibilities:
1. Source analysis: code, secrets, dependencies, configuration.
2. Static scans (Semgrep, Gitleaks, OSV-Scanner, Trivy) run independently of sandbox.
3. Passive DAST (OWASP ZAP) executed only when sandbox is ready and target hostname is whitelisted.
4. Active pentest prevention: never executed without explicit prior server authorization.
5. Scrubbing secrets and untrusted payloads before storage and LLM consumption.
6. Normalizing findings into FindingRecord with CWE/CVE mapping and fingerprints.
7. Preserving evidence provenance with SHA-256 and agent execution history.
"""

import hashlib
import logging
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from langgraph.graph import END, START, StateGraph

from ...config import settings
from ...products.source_check import source_type_of
from ...testing import evidence
from ...testing.adapters.base import RunContext
from ...testing.adapters.security_adapter import SecurityAdapter, SecurityOptions
from ..events import record_tool
from ..schemas.agent_contracts import SecurityLeadAnalysisOutput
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


def _capability_of(result_name: str) -> str:
    """Which planned check a scanner result belongs to."""
    n = result_name
    if "Semgrep" in n or "Code" in n or "SAST" in n:
        return "sast"
    if "Gitleaks" in n or "Secret" in n:
        return "secrets"
    if "Dependenc" in n or "OSV" in n or "osv-scanner" in n:
        return "dependencies"
    if "Config" in n or "Trivy" in n or "trivy" in n or "Hadolint" in n:
        return "configuration"
    if "ZAP" in n or "Web" in n or "Running app" in n:
        return "dast"
    return "sast"


def _resolve_product_root(product_id: str) -> Path | None:
    try:
        from ...workspace import product_dir
        pdir = product_dir(product_id)
        if pdir.is_dir():
            return pdir
    except Exception:
        pass
    return None


def security_intake_node(state: EngineeringState) -> dict[str, Any]:
    """Inspects source files for secrets, dependencies, and code patterns."""
    product_id = state.get("product_id", "")
    root = _resolve_product_root(product_id)
    
    has_code = False
    has_dependencies = False
    has_dockerfile = False
    
    if root and root.is_dir():
        # Code check
        has_code = bool(list(root.glob("**/*.py")) or list(root.glob("**/*.js")) or list(root.glob("**/*.ts")) or list(root.glob("**/*.go")))
        # Dependency check
        has_dependencies = bool(
            (root / "requirements.txt").exists()
            or (root / "package.json").exists()
            or (root / "pyproject.toml").exists()
            or (root / "go.mod").exists()
            or (root / "Pipfile.lock").exists()
        )
        # Dockerfile check
        has_dockerfile = bool(list(root.glob("**/Dockerfile*")))

    event = {
        "event": "security_intake_completed",
        "has_code": has_code,
        "has_dependencies": has_dependencies,
        "has_dockerfile": has_dockerfile,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    
    return {
        "trace_events": [event],
        "metadata": {
            "sec_has_code": has_code,
            "sec_has_dependencies": has_dependencies,
            "sec_has_dockerfile": has_dockerfile,
        },
    }


def security_plan_node(state: EngineeringState) -> dict[str, Any]:
    """Plans static security checks and conditional passive DAST."""
    meta = state.get("metadata", {})
    testing_bounds = state.get("testing_bounds")
    
    planned_checks: dict[str, CheckStateRecord] = {}
    
    # 1. Secret scanning is always planned
    cid_secrets = f"chk_sec_secrets_{uuid.uuid4().hex[:8]}"
    planned_checks[cid_secrets] = CheckStateRecord(
        check_execution_id=cid_secrets,
        capability="secrets",
        subgraph="security",
        status="planned",
        outcome="not-run",
        detail="Secret detection with Gitleaks",
    )
    
    # 2. SAST (Semgrep) is a core baseline check
    cid_sast = f"chk_sec_sast_{uuid.uuid4().hex[:8]}"
    planned_checks[cid_sast] = CheckStateRecord(
        check_execution_id=cid_sast,
        capability="sast",
        subgraph="security",
        status="planned",
        outcome="not-run",
        detail="Static application security testing with Semgrep",
    )
        
    # 3. Dependency scan (OSV / Trivy) is a core baseline check
    cid_deps = f"chk_sec_dependencies_{uuid.uuid4().hex[:8]}"
    planned_checks[cid_deps] = CheckStateRecord(
        check_execution_id=cid_deps,
        capability="dependencies",
        subgraph="security",
        status="planned",
        outcome="not-run",
        detail="Vulnerable dependency scan with OSV-Scanner and Trivy",
    )

    # 4. Container / config scan if containerfiles present or by default
    cid_cfg = f"chk_sec_config_{uuid.uuid4().hex[:8]}"
    planned_checks[cid_cfg] = CheckStateRecord(
        check_execution_id=cid_cfg,
        capability="configuration",
        subgraph="security",
        status="planned",
        outcome="not-run",
        detail="Container configuration and IaC scanning with Trivy",
    )

    # 5. Passive DAST (ZAP)
    cid_dast = f"chk_sec_dast_{uuid.uuid4().hex[:8]}"
    planned_checks[cid_dast] = CheckStateRecord(
        check_execution_id=cid_dast,
        capability="dast",
        subgraph="security",
        status="planned",
        outcome="not-run",
        detail="Passive baseline security testing with OWASP ZAP",
    )

    return {
        "check_states": planned_checks,
        "trace_events": [
            {
                "event": "security_plan_generated",
                "planned_checks_count": len(planned_checks),
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
    }


def security_execute_node(state: EngineeringState) -> dict[str, Any]:
    """Executes planned security scans with strict target allowlisting and scope enforcement."""
    exec_id = f"exec_sec_lead_{uuid.uuid4().hex[:8]}"
    started_at = datetime.now(UTC)
    
    product_id = state.get("product_id", "")
    workflow_run_id = state.get("workflow_run_id", "")
    root = _resolve_product_root(product_id)
    sandbox = state.get("sandbox")
    testing_bounds = state.get("testing_bounds")
    check_states = state.get("check_states", {})
    
    sec_checks = [c for c in check_states.values() if c.subgraph == "security" and c.status == "planned"]
    
    updated_checks: dict[str, CheckStateRecord] = {}
    new_findings: list[FindingRecord] = []
    new_provenance: dict[str, EvidenceProvenanceRecord] = {}
    
    target_url = sandbox.target_url if (sandbox and sandbox.target_url) else ""
    sandbox_ready = sandbox is not None and sandbox.status in ("ready", "running") and bool(target_url)

    # Enforce allowed hosts on target URL
    parsed_target = urlparse(target_url) if target_url else None
    target_host = (parsed_target.hostname if parsed_target else None) or ""
    allowed_hosts = testing_bounds.allowed_hosts if testing_bounds else ["127.0.0.1", "localhost"]
    host_authorized = bool(target_host) and (
        target_host in allowed_hosts or target_host in ("127.0.0.1", "localhost", "host.docker.internal")
    )
    
    # Prepare SecurityOptions for adapter
    opts = SecurityOptions(
        code=any(c.capability == "sast" for c in sec_checks),
        secrets=any(c.capability == "secrets" for c in sec_checks),
        dependencies=any(c.capability == "dependencies" for c in sec_checks),
        config=any(c.capability == "configuration" for c in sec_checks),
        web=any(c.capability == "dast" for c in sec_checks) and sandbox_ready and host_authorized,
    )

    # Process each check
    for chk in sec_checks:
        cid = chk.check_execution_id
        cap = chk.capability
        
        # DAST requires sandbox and authorized host
        if cap == "dast":
            if not sandbox_ready:
                updated_checks[cid] = CheckStateRecord(
                    check_execution_id=cid,
                    capability="dast",
                    subgraph="security",
                    status="blocked",
                    outcome="not-run",
                    detail=f"DAST blocked: sandbox not ready (status: {sandbox.status if sandbox else 'none'}).",
                    completed_at=datetime.now(UTC),
                )
                continue
            if not host_authorized:
                updated_checks[cid] = CheckStateRecord(
                    check_execution_id=cid,
                    capability="dast",
                    subgraph="security",
                    status="blocked",
                    outcome="not-run",
                    detail=f"DAST blocked: target host '{target_host}' not in allowed_hosts scope.",
                    completed_at=datetime.now(UTC),
                    error="Target scope violation",
                )
                continue

    # Execute security scans
    tool_run_id = f"run_{uuid.uuid4().hex[:12]}"
    work_dir = Path(tempfile.mkdtemp(prefix="sec_run_"))
    
    ctx = RunContext(
        run_id=tool_run_id,
        target_url=target_url,
        options=opts.model_dump(by_alias=True),
        work_dir=work_dir,
        product_root=root,
        discovery={},
        should_cancel=lambda: False,
        product_id=product_id,
        source_type=source_type_of(product_id),
        target_kind="sandbox",
    )
    
    try:
        adapter = SecurityAdapter()
        outcome = record_tool(adapter.tool, lambda: adapter.run(ctx), checks=sorted({c.capability for c in sec_checks}))

        # Map findings by capability
        for res in outcome.results:
            c_type = _capability_of(res.name)

            if res.status == "failed":  # a scan that could not run is not a finding
                sev_raw = (res.severity or "medium").lower()
                sev: SeverityLevel = sev_raw if sev_raw in ("critical", "high", "medium", "low", "info") else "medium"
                
                f_id = f"fnd_sec_{c_type}_{uuid.uuid4().hex[:8]}"
                new_findings.append(
                    FindingRecord(
                        finding_id=f_id,
                        source=c_type,
                        severity=sev,
                        title=res.name[:200],
                        description=(res.description or res.error or "Security check violation")[:2000],
                        fingerprint=_compute_fingerprint(c_type, res.name, res.description or ""),
                        location={"scanner": outcome.tool, "check": res.name},
                        cwe_id=res.code if res.code and res.code.startswith("CWE") else None,
                    )
                )

        # Scans that could not run (no Docker, scanner error) are not passes.
        not_run: dict[str, str] = {}
        for res in outcome.results:
            if res.status in ("error", "blocked"):
                cap_of = _capability_of(res.name)
                not_run.setdefault(cap_of, res.error or res.description or res.status)
        whole_run_failed = outcome.status in ("blocked", "error", "cancelled")

        # Update remaining non-blocked check states
        for chk in sec_checks:
            cid = chk.check_execution_id
            if cid in updated_checks:
                continue  # already marked blocked (e.g. DAST without sandbox)

            cap = chk.capability
            if whole_run_failed or cap in not_run:
                why = (outcome.detail if whole_run_failed else not_run[cap]) or "The scanner could not run"
                updated_checks[cid] = CheckStateRecord(
                    check_execution_id=cid,
                    capability=cap,
                    subgraph="security",
                    status="blocked" if outcome.status == "blocked" else "failed",
                    outcome="not-run",
                    run_id=tool_run_id,
                    detail=f"{cap} scan did not run: {str(why)[:200]}",
                    error=str(why)[:500],
                    completed_at=datetime.now(UTC),
                )
                continue

            cap_findings = [f for f in new_findings if f.source == cap]

            check_outcome: CheckOutcome = "not-passed" if cap_findings else "passed"
            check_status: CheckStatus = "done"

            updated_checks[cid] = CheckStateRecord(
                check_execution_id=cid,
                capability=cap,
                subgraph="security",
                status=check_status,
                outcome=check_outcome,
                run_id=tool_run_id,
                detail=f"{cap} scan completed: {len(cap_findings)} finding(s) detected",
                completed_at=datetime.now(UTC),
            )

        # Link each scanner artifact to the check capability it supports.
        checks_by_capability = {check.capability: check for check in updated_checks.values()}
        capabilities_by_tool = {
            "gitleaks": ["secrets"],
            "semgrep": ["sast"],
            "osv-scanner": ["dependencies"],
            "trivy": ["dependencies", "configuration"],
            "zap": ["dast"],
        }
        for art in outcome.artifacts:
            art_name = art.get("name", "report.json")
            art_sha = art.get("sha256")
            art_bytes = art.get("bytes", 0)
            art_id = f"art_sec_{uuid.uuid4().hex[:10]}"
            tool_key = art_name.rsplit(".", 1)[0].rsplit("_", 1)[0].lower()
            artifact_capabilities = capabilities_by_tool.get(tool_key, [])
            linked = next((checks_by_capability[c] for c in artifact_capabilities if c in checks_by_capability), None)
            
            if art_sha and len(art_sha) == 64:
                new_provenance[art_id] = EvidenceProvenanceRecord(
                    artifact_id=art_id,
                    source_agent="security_organization",
                    source_check_id=linked.check_execution_id if linked else None,
                    sha256=art_sha,
                    size_bytes=art_bytes,
                    content_type="application/json" if art_name.endswith(".json") else "text/plain",
                    storage_path=str(evidence.run_dir(tool_run_id) / art_name),
                    metadata={"capabilities": artifact_capabilities, "filename": art_name},
                )

    except Exception as exc:
        log.exception("Security adapter execution failed")
        for chk in sec_checks:
            cid = chk.check_execution_id
            if cid not in updated_checks:
                updated_checks[cid] = CheckStateRecord(
                    check_execution_id=cid,
                    capability=chk.capability,
                    subgraph="security",
                    status="failed",
                    outcome="not-passed",
                    completed_at=datetime.now(UTC),
                    error=str(exc)[:500],
                    detail=f"Scanner execution error: {str(exc)[:200]}",
                )

    # Security Lead Analysis Summary
    passed_cnt = sum(1 for c in updated_checks.values() if c.outcome == "passed")
    failed_cnt = sum(1 for c in updated_checks.values() if c.outcome == "not-passed")
    blocked_cnt = sum(1 for c in updated_checks.values() if c.status == "blocked")
    
    max_sev = "info"
    if any(f.severity == "critical" for f in new_findings):
        max_sev = "critical"
    elif any(f.severity == "high" for f in new_findings):
        max_sev = "high"
    elif any(f.severity == "medium" for f in new_findings):
        max_sev = "medium"
    elif any(f.severity == "low" for f in new_findings):
        max_sev = "low"

    agent_record = AgentExecutionRecord(
        execution_id=exec_id,
        agent_id="security_lead",
        subgraph="security",
        lifecycle_status="completed",
        started_at=started_at,
        completed_at=datetime.now(UTC),
        metrics={
            "scans_executed": len(updated_checks),
            "passed": passed_cnt,
            "failed": failed_cnt,
            "blocked": blocked_cnt,
            "total_findings": len(new_findings),
            "max_severity": max_sev,
        },
    )

    sec_output = SecurityLeadAnalysisOutput(
        summary=f"Security Organization executed {len(updated_checks)} scans ({passed_cnt} clean, {failed_cnt} with findings, {blocked_cnt} blocked). Max severity: {max_sev}.",
        planned_static_checks=[c for c in updated_checks.values() if c.capability != "dast"],
        planned_dynamic_checks=[c for c in updated_checks.values() if c.capability == "dast"],
        requires_approval_for_active=False,
        findings=new_findings,
        max_severity_found=max_sev if new_findings else None,
    )

    sec_intel_report = None
    try:
        from ...intelligence.reasoning import correlate_security_findings
        sec_intel = correlate_security_findings(new_findings, run_id=workflow_run_id)
        sec_intel_report = sec_intel.model_dump()
    except Exception as exc:
        log.warning("Security correlation failed: %s", exc)

    return {
        "check_states": updated_checks,
        "findings": new_findings,
        "evidence_provenance": new_provenance,
        "agent_executions": {exec_id: agent_record},
        "metadata": {
            "security_lead_output": sec_output.model_dump(),
            "security_intelligence_report": sec_intel_report,
        },
        "trace_events": [
            {
                "event": "security_execution_completed",
                "execution_id": exec_id,
                "findings_count": len(new_findings),
                "max_severity": max_sev,
                "timestamp": datetime.now(UTC).isoformat(),
            }
        ],
    }


def build_security_subgraph() -> Any:
    """Builds and compiles the Security Organization Subgraph on EngineeringState."""
    workflow = StateGraph(EngineeringState)
    
    workflow.add_node("security_intake", security_intake_node)
    workflow.add_node("security_plan", security_plan_node)
    workflow.add_node("security_execute", security_execute_node)
    
    workflow.add_edge(START, "security_intake")
    workflow.add_edge("security_intake", "security_plan")
    workflow.add_edge("security_plan", "security_execute")
    workflow.add_edge("security_execute", END)
    
    return workflow.compile()

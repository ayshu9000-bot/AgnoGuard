"""The agents AgnoGuard has, and the ones planned.

Built agents really exist in the code. Planned ones are shown as planned: nothing here runs them.
Every agent follows the same rules: it proposes, fixed code checks and decides; the AI never sets
a verdict or a severity; anything that changes data needs a person's approval.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ai_settings
from .models import AgentConfig, AgentRun, Explanation, Product, Report, TestPlan, TestRun


CRITICAL_AGENTS: frozenset[str] = frozenset({
    "orchestrator",
    "orchestrator-agent",
    "policy-engine",
    "testing-agent",
    "qa-lead",
    "security-lead",
    "devops-lead",
})


def _org_for_category(category: str) -> str:
    cat = (category or "").lower()
    if cat in ("testing", "qa"):
        return "qa"
    if cat == "security":
        return "security"
    return "devops"


@dataclass(frozen=True)
class AgentDef:
    id: str
    name: str
    category: str  # planning | testing | security | deployment | monitoring
    built: bool
    uses_ai: bool
    summary: str
    rule: str
    inspired_by: str | None = None  # the AWS service the pattern comes from


AGENTS: tuple[AgentDef, ...] = (
    # ── Built Engineering Lead & Core Agents ──
    AgentDef("orchestrator-agent", "Orchestrator Agent", "planning", True, True, "Master Engineering Orchestrator coordinating all organizations.", "Full lifecycle coordination."),
    AgentDef("qa-lead", "QA Lead Agent", "testing", True, True, "Plans, executes, and verifies functional, API, browser, and performance testing suites.", "Proposes tests and validates coverage."),
    AgentDef("security-lead", "Security Lead Agent", "security", True, True, "Discovers vulnerabilities, scans secrets and dependencies, and performs authorized penetration testing.", "SAST, DAST, SCA and secrets audit."),
    AgentDef("devops-lead", "DevOps Lead Agent", "deployment", True, True, "Evaluates container readiness, configures progressive delivery, and maintains production health.", "Container and deployment verification."),
    AgentDef("evidence-auditor", "Evidence Auditor Agent", "security", True, False, "Audits evidence packages and verifies integrity against cryptographic policies.", "Fixed rules. No AI."),
    AgentDef("testing-agent", "Testing Agent", "planning", True, True, "Plain request to a checked test plan.", "Proposes only. You approve. Limits enforced."),
    AgentDef("ui-journeys", "UI Journey Agent", "testing", True, True, "Uses the app like a visitor.", "Every step checked. No form sent without approval."),
    AgentDef("failure-explainer", "Failure Explainer Agent", "monitoring", True, True, "Explains a failed build.", "Advisory. Never changes a result."),
    AgentDef("api-actions", "API Action Agent", "testing", True, False, "Follows an id from a list to its item, from the API spec.", "GET only. Sends no data. Fixed code.", "Bedrock Agents"),
    AgentDef("orchestrator", "Orchestrator Agent", "planning", True, False, "Runs the checks in order.", "Fixed code. No AI."),
    AgentDef("policy-engine", "Policy Engine Agent", "security", True, False, "PASS, FAIL or INCONCLUSIVE.", "Fixed rules. No AI."),
    # ── Planned, AWS-inspired ──
    AgentDef("remediation", "Remediation Agent", "security", False, True, "Finding to fix, as a diff.", "Diff only. The scanner must confirm the fix.", "Amazon Q Developer"),
    AgentDef("upgrade", "Upgrade Agent", "deployment", False, True, "Moves old packages and runtimes forward.", "Builds and tests in the sandbox. Diff only.", "Amazon Q Code Transformation"),
    AgentDef("developer", "Developer Agent", "planning", False, True, "Issue to plan, diff and tests.", "Scratch copy. Never pushes.", "Amazon Q Developer"),
    AgentDef("reachability", "Reachability Agent", "security", False, True, "Is the vulnerable code actually used?", "Adds a note. Never changes a severity.", "Amazon Inspector"),
    AgentDef("ops", "Ops Agent", "monitoring", False, True, "Finds patterns in run logs and metrics.", "Reads only. Advisory.", "DevOps Guru"),
)


def _busy(db: Session) -> dict[str, tuple[str, str | None]]:
    """agent id -> (what it is doing, product id), for the agents working right now."""
    busy: dict[str, tuple[str, str | None]] = {}
    plan = db.scalars(select(TestPlan).where(TestPlan.status.in_(("drafting", "running"))).order_by(TestPlan.created_at.desc())).first()
    if plan:
        busy["testing-agent"] = ("Planning tests" if plan.status == "drafting" else "Running a plan", plan.product_id)
    for run in db.scalars(select(TestRun).where(TestRun.status.in_(("queued", "running"))).order_by(TestRun.created_at.desc())):
        busy.setdefault("orchestrator", (f"Running the {run.capability} check", run.product_id))
        if run.capability == "api" and run.options.get("chainCalls", True):
            busy.setdefault("api-actions", ("Following links in the API", run.product_id))
        if run.capability == "ui" and run.options.get("journeys"):
            busy.setdefault("ui-journeys", ("Walking the app", run.product_id))
    exp = db.scalars(select(Explanation).where(Explanation.status == "pending")).first()
    if exp:
        busy["failure-explainer"] = ("Explaining a failure", exp.product_id)
    rep = db.scalars(select(Report).where(Report.status.in_(("queued", "building")))).first()
    if rep:
        busy["policy-engine"] = ("Deciding the verdict", rep.product_id)
    return busy


def listing(db: Session) -> list[dict]:
    """Every agent with its state: running now, idle, or disabled (planned, or no AI key)."""
    from .agent_platform.registry import AgentRegistry

    has_key = bool(ai_settings.status()["configured"])
    busy = _busy(db)
    global_cfgs = {
        c.agent_id: c
        for c in db.scalars(select(AgentConfig).where(AgentConfig.product_id.is_(None))).all()
    }
    turned_off = {aid for aid, c in global_cfgs.items() if not c.enabled}
    latest_failed = set(
        db.scalars(
            select(AgentRun.agent_id).where(AgentRun.status.in_(("failed", "timed_out")))
        )
    )
    verified_runs = set(
        db.scalars(
            select(AgentRun.agent_id).where(AgentRun.status == "completed")
        )
    )
    out = []
    for a in AGENTS:
        objective = product_id = None
        cfg = global_cfgs.get(a.id)
        reg_def = AgentRegistry.get_definition(a.id)
        assigned_model = cfg.model_override if cfg and cfg.model_override else (reg_def.default_model if reg_def else None)
        assigned_tools = list(reg_def.supported_tools) if reg_def and reg_def.supported_tools else []

        if not a.built:
            state, event = "disabled", "Planned"
            dev_status = "PLANNED"
            runtime_status = "UNAVAILABLE"
        elif a.id in turned_off:
            state, event = "disabled", "Turned off"
            dev_status = "VERIFIED" if (a.id in verified_runs or not a.uses_ai) else "IMPLEMENTED"
            runtime_status = "DISABLED"
        elif a.uses_ai and not has_key:
            state, event = "disabled", "Needs an AI key"
            dev_status = "VERIFIED" if a.id in verified_runs else "IMPLEMENTED"
            runtime_status = "UNAVAILABLE"
        elif a.id in busy:
            (objective, product_id), state, event = busy[a.id], "running", None
            dev_status = "TESTING" if a.id not in verified_runs and a.uses_ai else "VERIFIED"
            runtime_status = "RUNNING"
        elif a.id in latest_failed and a.id not in verified_runs:
            state, event = "idle", None
            dev_status = "IMPLEMENTED"
            runtime_status = "FAILED"
        else:
            state, event = "idle", None
            dev_status = "VERIFIED" if (a.id in verified_runs or not a.uses_ai) else "IMPLEMENTED"
            runtime_status = "ENABLED"
        product = db.get(Product, product_id) if product_id else None
        default_prompt = (reg_def.system_prompt if reg_def else "") or a.rule or ""
        saved_prompt = cfg.parameters.get("system_prompt") if cfg and isinstance(cfg.parameters, dict) else None
        effective_prompt = saved_prompt or default_prompt

        params = cfg.parameters if cfg and isinstance(cfg.parameters, dict) else {}
        out.append({
            "id": a.id, "name": a.name, "category": a.category, "organization": _org_for_category(a.category),
            "role": params.get("role") or "",
            "provider": (cfg.provider_override if cfg else None) or (reg_def.default_provider if reg_def else None),
            "enabled": a.built and a.id not in turned_off,
            "custom": False,
            "state": state, "developmentStatus": dev_status, "runtimeStatus": runtime_status,
            "critical": a.id in CRITICAL_AGENTS,
            "assignedModel": assigned_model,
            "assignedTools": assigned_tools,
            "currentObjective": objective, "assessmentId": None, "productName": product.name if product else None,
            "startedAt": None, "lastEvent": event,
            "built": a.built, "usesAi": a.uses_ai, "summary": a.summary, "rule": a.rule, "inspiredBy": a.inspired_by,
            "systemPrompt": effective_prompt, "defaultSystemPrompt": default_prompt,
        })  # fmt: skip
    return out


def inventory(db: Session) -> list[dict]:
    """Every registered agent: the built-in ones (listing) and the custom ones created in Agent Studio."""
    from .models import CustomAgent  # noqa: PLC0415

    items = listing(db)
    known = {i["id"] for i in items}
    for c in db.scalars(select(CustomAgent).order_by(CustomAgent.name)).all():
        if c.id in known:
            continue
        planned = c.development_status == "Planned"
        on = c.enabled and not planned
        items.append({
            "id": c.id, "name": c.name, "category": c.category, "organization": c.organization, "role": c.role,
            "provider": c.provider, "enabled": on, "custom": True,
            "state": "idle" if on else "disabled", "developmentStatus": c.development_status.upper().replace(" ", "_"),
            "runtimeStatus": "UNAVAILABLE" if planned else ("ENABLED" if on else "DISABLED"),
            "critical": False, "assignedModel": c.model, "assignedTools": list(c.assigned_tools or []),
            "currentObjective": None, "assessmentId": None, "productName": None, "startedAt": None,
            "lastEvent": None if on else ("Planned" if planned else "Turned off"),
            "built": not planned, "usesAi": True, "summary": c.description or c.purpose, "rule": "; ".join(c.restrictions or []),
            "inspiredBy": None, "systemPrompt": c.system_prompt, "defaultSystemPrompt": c.system_prompt,
        })  # fmt: skip
    return items

"""The agents AgnoGuard has, and the ones planned.

Built agents really exist in the code. Planned ones are shown as planned: nothing here runs them.
Every agent follows the same rules: it proposes, fixed code checks and decides; the AI never sets
a verdict or a severity; anything that changes data needs a person's approval.
"""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import ai_settings
from .models import Explanation, Product, Report, TestPlan, TestRun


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
    # ── Built ──
    AgentDef("testing-agent", "Testing Agent", "planning", True, True, "Plain request to a checked test plan.", "Proposes only. You approve. Limits enforced."),
    AgentDef("ui-journeys", "UI Journey Agent", "testing", True, True, "Uses the app like a visitor.", "Every step checked. No form sent without approval."),
    AgentDef("failure-explainer", "Failure Explainer", "monitoring", True, True, "Explains a failed build.", "Advisory. Never changes a result."),
    AgentDef("orchestrator", "Orchestrator", "planning", True, False, "Runs the checks in order.", "Fixed code. No AI."),
    AgentDef("policy-engine", "Policy Engine", "security", True, False, "PASS, FAIL or INCONCLUSIVE.", "Fixed rules. No AI."),
    # ── Planned, AWS-inspired ──
    AgentDef("remediation", "Remediation Agent", "security", False, True, "Finding to fix, as a diff.", "Diff only. The scanner must confirm the fix.", "Amazon Q Developer"),
    AgentDef("upgrade", "Upgrade Agent", "deployment", False, True, "Moves old packages and runtimes forward.", "Builds and tests in the sandbox. Diff only.", "Amazon Q Code Transformation"),
    AgentDef("developer", "Developer Agent", "planning", False, True, "Issue to plan, diff and tests.", "Scratch copy. Never pushes.", "Amazon Q Developer"),
    AgentDef("reachability", "Reachability Agent", "security", False, True, "Is the vulnerable code actually used?", "Adds a note. Never changes a severity.", "Amazon Inspector"),
    AgentDef("api-actions", "API Action Agent", "testing", False, True, "Chains calls from the API spec.", "Read-only. Approval to change data.", "Bedrock Agents"),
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
    has_key = bool(ai_settings.status()["configured"])
    busy = _busy(db)
    out = []
    for a in AGENTS:
        objective = product_id = None
        if not a.built:
            state, event = "disabled", "Planned"
        elif a.uses_ai and not has_key:
            state, event = "disabled", "Needs an AI key"
        elif a.id in busy:
            (objective, product_id), state, event = busy[a.id], "running", None
        else:
            state, event = "idle", None
        product = db.get(Product, product_id) if product_id else None
        out.append({
            "id": a.id, "name": a.name, "category": a.category, "state": state,
            "currentObjective": objective, "assessmentId": None, "productName": product.name if product else None,
            "startedAt": None, "lastEvent": event,
            "built": a.built, "usesAi": a.uses_ai, "summary": a.summary, "rule": a.rule, "inspiredBy": a.inspired_by,
        })  # fmt: skip
    return out

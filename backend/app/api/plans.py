"""Testing plans: the owner describes what to test in plain language, the AI writes a plan,
the owner approves it, AgnoGuard runs it. See app/planner.py for the safety rules."""

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit, planner
from ..db import get_db
from ..models import TestPlan
from ..schemas import Camel, ListResponse
from ..security import User, current_user
from .products import get_owned

router = APIRouter(tags=["plans"])


class PlanIn(Camel):
    request: str = Field(min_length=5, max_length=1000)

    @field_validator("request")
    @classmethod
    def tidy(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 5:
            raise ValueError("Describe what to test in a few words.")
        return v


class PlanRunIn(Camel):
    approved: bool = False


class PlanItemOut(Camel):
    id: str
    capability: str
    title: str
    why: str
    options: dict[str, Any]
    needs_approval: bool
    status: str
    detail: str | None
    run_id: str | None
    failed: int | None


class NotPlannedOut(Camel):
    what: str
    why: str


class PlanOut(Camel):
    id: str
    product_id: str
    request: str
    status: str
    summary: str | None
    items: list[PlanItemOut]
    not_planned: list[NotPlannedOut]
    error: str | None
    model: str | None
    needs_approval: bool
    approved_by: str | None
    created_at: datetime


def _out(plan: TestPlan) -> PlanOut:
    return PlanOut.model_validate(planner.out(plan))


def _get(db: Session, plan_id: str) -> TestPlan:
    plan = db.get(TestPlan, plan_id)
    if plan is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Plan not found.")
    return plan


@router.post("/products/{product_id}/plans", response_model=PlanOut, status_code=status.HTTP_201_CREATED)
def make_plan(product_id: str, body: PlanIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> PlanOut:
    product = get_owned(db, product_id, user)
    try:
        plan = planner.create(db, product, body.request, user)
    except planner.PlanError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "plan.create", "test_plan", plan.id, {"length": len(body.request)}, request)
    return _out(plan)


@router.get("/products/{product_id}/plans", response_model=ListResponse[PlanOut])
def list_plans(product_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> ListResponse[PlanOut]:
    get_owned(db, product_id, user)
    plans = db.scalars(select(TestPlan).where(TestPlan.product_id == product_id).order_by(TestPlan.created_at.desc()).limit(10)).all()
    return ListResponse(items=[_out(p) for p in plans], total=len(plans))


@router.get("/plans/{plan_id}", response_model=PlanOut)
def get_plan(plan_id: str, db: Session = Depends(get_db), user: User = Depends(current_user)) -> PlanOut:
    return _out(_get(db, plan_id))


@router.post("/plans/{plan_id}/run", response_model=PlanOut)
def run_plan(plan_id: str, body: PlanRunIn, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> PlanOut:
    plan = _get(db, plan_id)
    product = get_owned(db, plan.product_id, user)
    try:
        planner.start(db, plan, product, user, body.approved)
    except planner.PlanError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "plan.run", "test_plan", plan.id, {"approved": body.approved, "checks": [i["capability"] for i in plan.items]}, request)
    return _out(plan)


@router.post("/plans/{plan_id}/cancel", response_model=PlanOut)
def cancel_plan(plan_id: str, request: Request, db: Session = Depends(get_db), user: User = Depends(current_user)) -> PlanOut:
    plan = _get(db, plan_id)
    try:
        planner.cancel(db, plan)
    except planner.PlanError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
    audit.record(db, user.id, "plan.cancel", "test_plan", plan.id, request=request)
    return _out(plan)

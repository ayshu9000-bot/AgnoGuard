"""Job Queue Adapter bridging AgentRuntime to AgnoGuard's jobs.py runner."""

from sqlalchemy.orm import Session

from app.jobs import handler
from app.models import Job
from ..runtime import AgentRuntime


@handler("agent.run")
def handle_agent_run(db: Session, job: Job) -> None:
    """Handler registered on AgnoGuard's background job queue."""
    run_id = job.payload.get("run_id")
    if not run_id:
        return
    AgentRuntime.execute_run(run_id)

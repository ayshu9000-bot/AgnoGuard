from fastapi import APIRouter

from . import agent_command_center, agent_management, agents, auth, autonomous, deployments, llm_proxy, passport, plans, platform, products, reports, settings, system_logs, testing, workflow

router = APIRouter()
router.include_router(autonomous.router)
router.include_router(agent_command_center.router)
router.include_router(agent_management.router)
router.include_router(llm_proxy.router)
router.include_router(reports.router)
router.include_router(passport.router)
router.include_router(deployments.router)
router.include_router(auth.router)
router.include_router(platform.router)
router.include_router(products.router)
router.include_router(settings.router)
router.include_router(testing.router)
router.include_router(plans.router)
router.include_router(agents.router)
router.include_router(agents.runs_router)
router.include_router(agents.tools_router)
router.include_router(workflow.router)
router.include_router(system_logs.router)

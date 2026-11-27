# AgnoGuard documentation

AgnoGuard checks a software product before it ships. You give it a GitHub link or a ZIP, choose what to check (testing, security, deployment readiness), and it fetches the code, builds and runs the app in an isolated sandbox, runs the checks and collects evidence. A report emailed to the product owner is planned (Phases 11–12).

These docs describe what is built today. They are updated together with every change: see [changelog.md](changelog.md).

## Start here

| Doc | What it covers |
|---|---|
| [user-guide.md](user-guide.md) | For users: adding a product, what you see, what to do when it stops |
| [workflow.md](workflow.md) | The end-to-end flow, from "Add product" to results, and every status you can see in the UI |
| [architecture.md](architecture.md) | Components, data model, job queue, folders on disk |
| [configuration.md](configuration.md) | `backend/.env`: AI key, GitHub token, upload size, sandbox and test limits |
| [development.md](development.md) | Running AgnoGuard, Git and CI, tests |

## Features

| Doc | What it covers |
|---|---|
| [product-intake.md](product-intake.md) | Adding a product from GitHub or ZIP; static discovery |
| [assessments.md](assessments.md) | Assessment types, checks, check states, progress steps |
| [ai-explanations.md](ai-explanations.md) | AI explains build/start failures to the owner |
| [sandbox.md](sandbox.md) | Building and running the app in Docker, limits, lifecycle |
| [api-testing.md](api-testing.md) | API checks with Schemathesis |
| [performance-testing.md](performance-testing.md) | Load tests with Locust |
| [ui-testing.md](ui-testing.md) | Browser check of the app's pages |
| [deployment-readiness.md](deployment-readiness.md) | Is the app ready to deploy: health, Dockerfile, dependencies, CI, docs |
| [manual-test-checklist.md](manual-test-checklist.md) | What to test by hand, step by step |
| [security-testing.md](security-testing.md) | Security scans: secrets, code, dependencies, configuration, running app |
| [security-assessment-enhancement-plan.md](security-assessment-enhancement-plan.md) | Security v2.0: Reachability engine, active API security, threat modeling, safe PoC verification |
| [testing-agent.md](testing-agent.md) | Describe what to test in plain language; the AI plans, you approve, it runs |
| [agent-studio.md](agent-studio.md) | Agents (built and planned), Workflow canvas, Live |
| [design-system.md](design-system.md) | Colours, shapes, motion, the shared components |
| [new-scan.md](new-scan.md) | One flow: target, instructions, progress, findings with proof, report |
| [workflows.md](workflows.md) | Order, on/off and conditions for an assessment's checks |
| [reports.md](reports.md) | The verdict (fixed rules), the HTML/PDF report, Finish now |
| [database.md](database.md) | PostgreSQL on this PC: setup, migrations, backups |
| [ai-agents.md](ai-agents.md) | Which AI agents to add, in what order, and the rules they follow |
| [users-and-roles.md](users-and-roles.md) | Sign-in, admin / tester / viewer, managing users |
| [security-model.md](security-model.md) | Every safety control and why it exists |
| [api-contract.md](api-contract.md) | REST endpoints the frontend uses |

## Planning

| Doc | What it covers |
|---|---|
| [roadmap.md](roadmap.md) | Phases: done, next, planned |
| [gaps-and-limitations.md](gaps-and-limitations.md) | Every known gap in one place: missing, simulated, unverified |
| [limitations.md](limitations.md) | What can stop a project from being tested, and what to do |
| [production-readiness.md](production-readiness.md) | How far from production, limitations, improvements |
| [frontend-audit.md](frontend-audit.md) | Every screen: what works, what is misleading, what is empty |
| [changelog.md](changelog.md) | What changed, by date |

# AgnoGuard

AgnoGuard checks a software product before it ships. Give it a GitHub link or a ZIP, choose what to check (testing, security, deployment readiness) and who owns it. It fetches and analyses the code, builds and runs the app in an isolated Docker sandbox, runs the checks, and keeps the evidence.

## What works today

| Area | Status |
|---|---|
| Add product from GitHub (any common link form) or ZIP | Done |
| Static discovery (languages, frameworks, start commands, API specs) | Done |
| Assessment types, owner email, progress steps, per-check states | Done |
| Sandbox: build and run the app in Docker with strict limits | Done |
| API testing (Schemathesis) | Done |
| Performance testing (Locust) | Done |
| UI testing, security checks, deployment readiness | Planned |
| Verdict, report, email to the owner | Planned |

## Run

Double-click `start-agnoguard.cmd`, or see [docs/development.md](docs/development.md). Needs Docker Desktop running for the sandbox.

- App: http://localhost:5173
- API docs: http://127.0.0.1:8000/docs

## Documentation

Everything is in [docs/](docs/README.md): the [workflow](docs/workflow.md), the [architecture](docs/architecture.md), one doc per feature, the [security model](docs/security-model.md), the [roadmap](docs/roadmap.md) and the [changelog](docs/changelog.md). The docs are updated with every change.

## Layout

```
backend/    FastAPI API, job queue, intake, discovery, sandbox, testing adapters, tests
frontend/   React app (Vite, TypeScript, Tailwind)
docs/       documentation
start-agnoguard.cmd   one-click start
```

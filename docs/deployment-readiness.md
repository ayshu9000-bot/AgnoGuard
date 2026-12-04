# Deployment readiness (Phase 9)

The **Deployment** check answers: could this app be deployed and operated? It reads the running app and the source. It never deploys anything.

Needs a running app (sandbox, or an authorised non-production Live URL). Starts by itself in an assessment once the app is up (after Performance, before Security). **Run** on the product page lets you name a health path.

## What it checks

| Result | Source | Gap severity |
|---|---|---|
| App builds and starts | Passed when the sandbox built and started it. Skipped for a Live URL (the build wasn't checked) | – |
| App answers requests | GET `/`; HTTP 500 or higher is a gap | high |
| Health endpoint | Tries your path, then `/health`, `/healthz`, `/health/live`, `/ready`, `/readyz`, `/livez`, `/status`, `/api/health`, `/actuator/health`. A catch-all HTML page that answers 200 for every path doesn't count | medium |
| Dockerfile | The repository has one (AgnoGuard's generated sandbox Dockerfile doesn't count) | medium |
| .dockerignore | Present next to a Dockerfile | low |
| Dockerfile lint | Hadolint v2.12.0 in a throwaway container with no network. Errors are medium, warnings low; style notes are only in the evidence | medium / low |
| Pinned dependencies | npm/yarn/pnpm/composer/go/bundler lock file; Python lock file or at least 80% `==` pins in requirements | low |
| Environment variables documented | `.env.example` when the code reads environment variables | low |
| Continuous integration | GitHub Actions, GitLab CI, Jenkins, Azure, CircleCI, Bitbucket, Travis | low |
| Automated tests | Test config or a tests folder | low |
| README | Present | low |

Each gap shows what was found and **What to do**. Results that can't be judged are **Skipped** (no Dockerfile means no .dockerignore check; an unsupported package manager means no lock check) and a linter that can't run is an error. None of these count as passed.

Files above the source folder (a repo's `.github`, README) count, but nothing above the product's own workspace is ever read.

## Safety

- Read-only GET requests to the app. On Production targets it runs only when started by hand.
- Hadolint reads the Dockerfile in a container: no network, capabilities dropped, no mounts.
- Evidence: `deployment-checks.json` and the Hadolint report, with size and SHA-256.

## Limits

- It doesn't prove production behaviour: no restart or graceful-shutdown test, no memory or startup-time budget, no database migration or rollback check, no cloud or Kubernetes manifest review (Trivy's configuration scan in the Security check covers some of that).
- Compose-only repositories have no Dockerfile result of their own.
- Health detection is by common names; an unusual path needs the **Health path** field.
- Its findings count toward the assessment's verdict like any other check ([reports.md](reports.md)).

## Options (API)

`POST /products/{id}/test-runs` with `capability: "deployment"`: `healthPaths` (up to 5 paths), `dockerfileLint` (true), `requestTimeout` (1–30 s).

## Verified

`backend/tests/test_deployment_adapter.py`: a bare project shows every gap and nothing passes; a prepared project passes; parent-folder files count but never above the workspace; the health endpoint is found on one local app and a catch-all page is rejected on another; a real run with a real Hadolint container found the `latest` tag.

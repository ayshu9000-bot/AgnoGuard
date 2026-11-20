# Testing limitations

What can stop AgnoGuard from testing a project, or limit what a test proves. Grouped by stage. Each row says what you'll see and what to do. Items marked **(fixed)** are solved; the rest are open.

When AgnoGuard can't build a project, run it yourself and use **Live URL**: every check then runs against your copy.

## 1. Getting the code

| Limitation | What you see | What to do |
|---|---|---|
| Private repos need a token | "Repository not found" | Set `AGNOGUARD_GITHUB_TOKEN` in `backend/.env` |
| 60 GitHub downloads an hour without a token | "GitHub's hourly download limit was reached" | Set the token (5000 an hour) or wait |
| Size limit (default 200 MB) | "Repository is larger than … MB" | Raise `AGNOGUARD_MAX_UPLOAD_MB` |
| Git submodules and Git LFS files are not in GitHub's download | Missing folders, or tiny pointer files instead of real files | Upload a ZIP that includes them |
| Several apps in one repo | Only one is built (one with a Dockerfile, else `backend/`/`api/`/`server/`) | Link the folder you want: `github.com/o/r/tree/main/web` |

## 2. Building the app

| Limitation | What you see | What to do |
|---|---|---|
| Stacks built automatically: Node, Python (FastAPI, Flask, Django, Streamlit), plain PHP, static sites | "Can't tell how to start this app", "Laravel apps aren't supported yet" | Add a `Dockerfile`, or use Live URL |
| Fixed language versions (Python 3.12, Node 22) | Old projects fail to install | See section "Fixes" below |
| Old or abandoned dependencies (e.g. Python 2-era packages) | "Build failed" + AI explanation "Fix in your repository" | Update `requirements.txt` / `package.json` |
| No `requirements.txt`: packages guessed from imports | Build fails on a wrongly named package | Add `requirements.txt` |
| Compose apps (several services) | "Compose apps aren't supported yet" | Use Live URL |
| Build limit 15 min, 1 GB memory | "Build took too long" | Raise `AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S` / `_MEMORY` |
| Private package registries | `npm`/`pip` can't download | Not supported yet |

## 3. Running the app

| Limitation | What you see | What to do |
|---|---|---|
| No database is started (MySQL, Postgres, MongoDB, Redis) | Pages that read data show errors; tests report them | See "Fixes" |
| The app gets no environment variables or secrets | Features needing an API key fail (e.g. a chatbot without `GEMINI_API_KEY`) | See "Fixes" |
| Django migrations and sample data aren't run | Empty or broken pages | See "Fixes" |
| Calls to outside services (payments, email, cloud) | Those features fail or hang | Test against a staging Live URL |
| Login-protected pages and endpoints | Only public parts are tested | See "Fixes" |
| 30-minute lifetime, 1 CPU, 1 GB | App stops; heavy apps run slowly | Raise the limits in `.env` |
| Desktop, mobile, command-line programs, libraries | "Nothing to test here" | Nothing; security checks (Phase 8) will still apply |

## 4. The tests

| Check | Limitation |
|---|---|
| API | Needs an OpenAPI spec. Flask, PHP and Express apps usually have none → "No API spec found" |
| API | POST/PUT/PATCH/DELETE only with your approval in the Run dialog |
| API, Performance | Endpoints behind a login answer 401/403, so they're barely exercised |
| Performance | GET requests only: forms, login and checkout aren't load-tested |
| Performance | Path IDs are filled with `1`; if no record 1 exists, those requests get 404 |
| Performance | Numbers come from a 1-CPU sandbox: useful for comparing runs, not as production figures |
| UI, Security, Deployment | Not built yet (Phases 7–9) |
| Other protocols | gRPC, WebSockets, background workers and scheduled jobs aren't tested |

## 5. What results mean

- **"Passed" = no problem found** within the time and inputs tried. It doesn't prove the app is correct.
- **API test inputs are random.** Two runs can find different issues. The seed is recorded so a run can be repeated.
- **Blocked, skipped or errored is never a pass.** AgnoGuard always shows what it couldn't test.

## Fixes

| Limitation | Status |
|---|---|
| Per-product environment variables and secrets | Planned (next) |
| Language version from the project (`.nvmrc`, `engines`, `runtime.txt`, `.python-version`, `python_requires`) | Planned (next) |
| Database next to the app; Django migrations | Planned (next) |
| Logins for tests (a token or header sent with every request) | Planned (next) |
| Compose apps | Later |
| UI testing for sites without an API spec | Phase 7 |

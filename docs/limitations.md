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
| Language versions: Python 3.8–3.13 and Node 12–22 only. **(fixed)** The version is read from the project | Python 2: "Python 2 apps aren't supported" | Port the app to Python 3, or use Live URL |
| Old or abandoned dependencies. **(partly fixed)** Known legacy build errors (e.g. `use_2to3`) are retried once in compatibility mode (Python 3.8, older setuptools) | "Build failed · see logs (also in compatibility mode)" + AI explanation | Update `requirements.txt` / `package.json` |
| No `requirements.txt`: packages guessed from imports | Build fails on a wrongly named package | Add `requirements.txt` |
| Compose apps (several services) | "Compose apps aren't supported yet" | Use Live URL |
| Build limit 15 min, 1 GB memory | "Build took too long" | Raise `AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S` / `_MEMORY` |
| Private package registries | `npm`/`pip` can't download | Not supported yet |

## 3. Running the app

| Limitation | What you see | What to do |
|---|---|---|
| Databases. **(fixed)** PostgreSQL, MySQL, MongoDB and Redis are started next to the app when its dependencies or code use them. `.sql` files in the repo are loaded (up to 10 files, 20 MB) | Credentials read from env vars or config files AgnoGuard can't parse fall back to defaults; the app may fail to connect | Use the `DB_*` / `DATABASE_URL` variables, or set your own in **App settings → Environment** |
| Environment variables and secrets. **(fixed)** Set per product in **App settings → Environment** | Variables the code reads are suggested | Add the values, then restart the sandbox |
| Django migrations. **(fixed)** `migrate` runs before the app starts. Sample data (fixtures) is not loaded | Empty pages | Load data from a `.sql` dump, or use Live URL |
| Calls to outside services (payments, email, cloud, AI APIs). The running app has **no internet** by design | Those features fail | Test against a staging Live URL, or set `AGNOGUARD_SANDBOX_INTERNET=true` |
| Login-protected pages and endpoints. **(fixed for header logins)** Add a token or API key in **App settings → Test login**; it is sent with every test request | Cookie/form logins aren't supported yet | Use a header-based token |
| 30-minute lifetime, 1 CPU, 1 GB | App stops; heavy apps run slowly | Raise the limits in `.env` |
| Desktop, mobile, command-line programs, libraries | "Nothing to test here" | Nothing; the security scan still applies |

## 4. The tests

| Check | Limitation |
|---|---|
| API | Needs an OpenAPI spec. Flask, PHP and Express apps usually have none → "No API spec found" |
| API | POST/PUT/PATCH/DELETE only with your approval in the Run dialog |
| API, Performance | Endpoints behind a login answer 401/403 unless a **Test login** header is set |
| Performance | GET requests only: forms, login and checkout aren't load-tested |
| Performance | Path IDs are filled with `1`; if no record 1 exists, those requests get 404 |
| Performance | Numbers come from a 1-CPU sandbox: useful for comparing runs, not as production figures |
| Security | Pattern-based: finds known bad patterns, not every flaw. Needs dependency files (not guessed imports). The running-app scan is passive and doesn't test logins or forms. See [security-testing.md](security-testing.md#limits) |
| Deployment | Does not prove production behaviour: no restart, graceful-shutdown, memory or migration tests. See [deployment-readiness.md](deployment-readiness.md#limits) |
| Other protocols | gRPC, WebSockets, background workers and scheduled jobs aren't tested |

## 5. What results mean

- **"Passed" = no problem found** within the time and inputs tried. It doesn't prove the app is correct.
- **API test inputs are random.** Two runs can find different issues. The seed is recorded so a run can be repeated.
- **Blocked, skipped or errored is never a pass.** AgnoGuard always shows what it couldn't test.

## Fixes

| Limitation | Status |
|---|---|
| Per-product environment variables and secrets | Done |
| Language version from the project (`.python-version`, `runtime.txt`, `Pipfile`, `pyproject.toml`, `setup.py`, `.nvmrc`, `.node-version`, `volta`, `engines`) | Done |
| Compatibility-mode retry for legacy Python packages | Done |
| Database next to the app; Django migrations | Done |
| Logins for tests (a token or header sent with every request) | Done (headers) |
| Cookie / form logins for tests | Later |
| Compose apps | Later |
| UI testing for sites without an API spec | Done (page crawl + AI journeys, [ui-testing.md](ui-testing.md)) |
| Logging in through a login form in AI journeys | Later (needs saved test credentials; today: test-login headers) |

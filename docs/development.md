# Development

## Requirements

| Tool | Version used | Notes |
|---|---|---|
| Python | 3.12 (via `uv`) | `backend/.venv` |
| uv | portable, `%LOCALAPPDATA%\uv-portable\uv.exe` | installs and runs the backend |
| Node.js | 26 (portable, `%LOCALAPPDATA%\nodejs-portable\…`) | frontend; 20 LTS or newer works |
| Docker Desktop | 29.9 with WSL 2 | sandbox and UI tests; without it the Build step shows "Docker not installed" |

**Docker's disk lives on D:** (`D:\DockerData\wsl`; `%LOCALAPPDATA%\Docker\wsl` is a junction to it). Images and the 2 GB browser need room: if C: or D: fills up, Docker's storage turns read-only and every container fails with "read-only file system". To reclaim space: `docker builder prune` and `docker image prune`. AgnoGuard rebuilds what it needs.

## Run

One click: `start-agnoguard.cmd` in the repo root. It frees ports 8000 and 5173, starts the backend (minimised window) and the frontend, and opens http://localhost:5173.

**Docker Desktop must be running first**: the database (PostgreSQL) runs in it. The backend starts the database container if it's stopped. First time only: `uv run python -m app.pgsetup` in `backend` ([database.md](database.md)).

By hand:

```powershell
# backend
cd backend
& "$env:LOCALAPPDATA\uv-portable\uv.exe" sync
& "$env:LOCALAPPDATA\uv-portable\uv.exe" run uvicorn app.main:app --host 127.0.0.1 --port 8000

# frontend (second terminal)
cd frontend
npm install
npm run dev
```

API docs: http://127.0.0.1:8000/docs. The frontend proxies `/api` to the backend (`VITE_API_BASE_URL=/api/v1`).

The backend doesn't auto-reload: restart it after backend changes.

## Configuration

Everything (AI key, GitHub token, upload size, sandbox limits, automatic test settings) is in `backend/.env`, all prefixed `AGNOGUARD_`. See [configuration.md](configuration.md) for every option.

## Git and CI

- Git: per-user MinGit at `%LOCALAPPDATA%\mingit\cmd\git.exe` (not on PATH; add it, or call it by full path). Branch `main`.
- `.gitignore` keeps out `backend/.env`, `backend/data/` (database, product source, evidence), keys, virtualenvs, `node_modules`, build output.
- `.gitattributes`: LF line endings, CRLF for `.cmd`/`.ps1`.
- `.github/workflows/ci.yml` runs on every push and pull request once the repo is on GitHub: backend tests (`-m "not network and not docker"`) and frontend types, unit tests and build. Not yet run on GitHub: there is no remote yet.
- To publish: create an empty **private** GitHub repo, then `git remote add origin <url>` and `git push -u origin main`.

## Tests

```powershell
cd backend
uv run pytest -m "not network"     # everything offline (~2 min); includes real Locust runs and, when Docker is running, a real sandbox build
uv run pytest -m network           # live GitHub downloads (uses the 60/hour GitHub API allowance)
uv run pytest -m docker            # only the real-Docker sandbox test

cd ../frontend
npx tsc -b --noEmit                # types
npx vitest run                     # unit tests
npx vite build                     # production build
```

| Test file | Covers |
|---|---|
| `test_intake.py` | ZIP safety, GitHub link parsing, branch/folder resolution, clear errors (mocked GitHub) |
| `test_discovery.py` | Static discovery |
| `test_api.py` | Registration, assessments, targets, settings from `.env` (key never returned, can't be changed by API), config endpoint, upload limit, platform status |
| `test_sandbox.py` | Recipes, container flags, lifecycle (Docker CLI faked, real app behind it), delete mid-build, expiry, real Docker |
| `test_schemathesis_adapter.py` | Report parsing, options, real Schemathesis runs against the buggy API |
| `test_locust_adapter.py` | Limits, approval, endpoints from spec, stats parsing, real Locust runs, safety stop |
| `test_autorun.py` | Checks start by themselves in order with safe defaults; next-step messages |
| `test_github_live.py` (network) | Real GitHub: public repo, empty repo, wrong branch, missing repo |

Test isolation: each session uses a temporary data folder and a throwaway database (SQLite; or a fresh PostgreSQL database with `AGNOGUARD_TEST_POSTGRES_URL`, never the real one), and `SANDBOX_AUTOSTART` and `AUTO_RUN_CHECKS` are off unless a test turns them on, so tests never build images by accident. Sandbox containers are labelled with an instance id derived from the data folder, so a test run never cleans up your real sandboxes.

Controlled test targets live in `backend/tests/targets/`: `buggy_api.py` (known API bugs), `no_spec_api.py`, `perf_api.py` (fast, slow and failing endpoints).

## Conventions

- Every change updates the docs in this folder and adds a line to [changelog.md](changelog.md).
- UI copy is short and plain.
- Tools are pinned exactly; external processes get a fixed argument list, no shell, and a minimal environment.
- Use the editor's file tools rather than PowerShell `Set-Content`, which writes the wrong encoding.

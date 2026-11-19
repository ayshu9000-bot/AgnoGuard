# Development

## Requirements

| Tool | Version used | Notes |
|---|---|---|
| Python | 3.12 (via `uv`) | `backend/.venv` |
| uv | portable, `%LOCALAPPDATA%\uv-portable\uv.exe` | installs and runs the backend |
| Node.js | 26 (portable, `%LOCALAPPDATA%\nodejs-portable\…`) | frontend; 20 LTS or newer works |
| Docker Desktop | 29.9 with WSL 2 | sandbox; without it the Build step shows "Docker not installed" |

## Run

One click: `start-agnoguard.cmd` in the repo root. It frees ports 8000 and 5173, starts the backend (minimised window) and the frontend, and opens http://localhost:5173.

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

Environment variables (or `backend/.env`), all prefixed `AGNOGUARD_`:

| Variable | Default | Purpose |
|---|---|---|
| `DATA_DIR` | `backend/data` | Database, secrets key, workspaces, evidence |
| `MAX_UPLOAD_MB` | 200 | ZIP upload and GitHub archive limit |
| `MAX_EXTRACTED_MB` | 1024 | Extracted size limit |
| `MAX_FILES` | 50000 | Files per archive |
| `MAX_COMPRESSION_RATIO` | 200 | Zip-bomb guard |
| `GITHUB_TIMEOUT_S` | 60 | GitHub requests |
| `WORKER_THREADS` | 2 | Parallel background jobs |
| `DOCKER_PATH` | auto | Docker CLI; auto-detects PATH, then `C:\Program Files\Docker\Docker\resources\bin\docker.exe` |
| `SANDBOX_MEMORY` | `1g` | Container memory |
| `SANDBOX_CPUS` | `1.0` | Container CPUs |
| `SANDBOX_PIDS` | 256 | Container process limit |
| `SANDBOX_TTL_MINUTES` | 30 | Auto-stop |
| `SANDBOX_BUILD_TIMEOUT_S` | 900 | Build limit |
| `SANDBOX_HEALTH_TIMEOUT_S` | 120 | Wait for the app to answer |
| `SANDBOX_AUTOSTART` | true | Start the sandbox automatically after analysis |
| `AUTO_RUN_CHECKS` | true | Start ready checks automatically (safe defaults only) |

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
| `test_api.py` | Registration, assessments, targets, settings, platform status |
| `test_sandbox.py` | Recipes, container flags, lifecycle (Docker CLI faked, real app behind it), delete mid-build, expiry, real Docker |
| `test_schemathesis_adapter.py` | Report parsing, options, real Schemathesis runs against the buggy API |
| `test_locust_adapter.py` | Limits, approval, endpoints from spec, stats parsing, real Locust runs, safety stop |
| `test_autorun.py` | Checks start by themselves in order with safe defaults; next-step messages |
| `test_github_live.py` (network) | Real GitHub: public repo, empty repo, wrong branch, missing repo |

Test isolation: each session uses a temporary data folder, and `SANDBOX_AUTOSTART` and `AUTO_RUN_CHECKS` are off unless a test turns them on, so tests never build images by accident. Sandbox containers are labelled with an instance id derived from the data folder, so a test run never cleans up your real sandboxes.

Controlled test targets live in `backend/tests/targets/`: `buggy_api.py` (known API bugs), `no_spec_api.py`, `perf_api.py` (fast, slow and failing endpoints).

## Conventions

- Every change updates the docs in this folder and adds a line to [changelog.md](changelog.md).
- UI copy is short and plain.
- Tools are pinned exactly; external processes get a fixed argument list, no shell, and a minimal environment.
- Use the editor's file tools rather than PowerShell `Set-Content`, which writes the wrong encoding.

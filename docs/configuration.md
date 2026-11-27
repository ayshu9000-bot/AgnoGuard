# Configuration

All settings live in **`backend/.env`**. Edit the file, then restart AgnoGuard (run `start-agnoguard.cmd` again). The Settings page shows the current values but can't change them.

- `start-agnoguard.cmd` creates `backend/.env` from `backend/.env.example` on first run.
- `backend/.env` is ignored by Git: secrets never get committed. `backend/.env.example` is committed and documents every option.
- Every setting is optional; the defaults are safe for local use.

## Settings people change most

| Setting | Default | What it does |
|---|---|---|
| `AGNOGUARD_AI_PROVIDER` | `openrouter` | `openrouter`, `anthropic` or `ollama` (Ollama Cloud) |
| `AGNOGUARD_AI_MODEL` | provider default | e.g. `anthropic/claude-sonnet-4.5` (OpenRouter), `claude-opus-5-5` (Anthropic), `gpt-oss:120b` (Ollama Cloud). Use the provider's own model names |
| `AGNOGUARD_OLLAMA_BASE_URL` | `https://ollama.com` | Where Ollama requests go. Must be `https://` (`http://` only for `localhost`); anything else is refused and no key is sent |
| `AGNOGUARD_AI_API_KEY` | empty | The AI key. Used for failure explanations, UI testing and the Testing Agent. |
| `AGNOGUARD_AI_EXPLAIN_FAILURES` | false | Explain a failed build automatically. Off: the owner clicks **Explain** next to the logs (sends the redacted log end to the provider). See [ai-explanations.md](ai-explanations.md). |
| `AGNOGUARD_GITHUB_TOKEN` | empty | Lets AgnoGuard read **private repos** and raises GitHub's limit from 60 to 5000 downloads an hour. Use a fine-grained token with read-only "Contents". |
| `AGNOGUARD_MAX_UPLOAD_MB` | 200 | Largest ZIP upload or GitHub download. The Add product dialog shows the same limit. |
| `AGNOGUARD_MAX_EXTRACTED_MB` | 1024 | Largest size after unzipping |
| `AGNOGUARD_MAX_FILES` | 50000 | Most files in one product |

## Sandbox

| Setting | Default | What it does |
|---|---|---|
| `AGNOGUARD_SANDBOX_MEMORY` | `1g` | Memory for the running app |
| `AGNOGUARD_SANDBOX_CPUS` | `1.0` | CPUs for the running app |
| `AGNOGUARD_SANDBOX_PIDS` | 256 | Process limit inside the container |
| `AGNOGUARD_SANDBOX_TTL_MINUTES` | 30 | The app stops by itself after this |
| `AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S` | 900 | Time allowed to build |
| `AGNOGUARD_SANDBOX_HEALTH_TIMEOUT_S` | 120 | Time allowed for the app to answer after start |
| `AGNOGUARD_SANDBOX_DB_READY_TIMEOUT_S` | 300 | Time allowed for a database next to the app to be ready (its first start loads the repo's `.sql` files) |
| `AGNOGUARD_SANDBOX_AUTOSTART` | true | Build and start the app after analysis |
| `AGNOGUARD_SANDBOX_INTERNET` | false | Let the running app reach the internet. Off: no route out (builds still download packages). See [sandbox.md](sandbox.md#no-internet) |
| `AGNOGUARD_DOCKER_PATH` | auto | Path to `docker.exe` if it isn't found |

## Automatic test runs

| Setting | Default | Allowed | What it does |
|---|---|---|---|
| `AGNOGUARD_AUTO_RUN_CHECKS` | true | | Start checks by themselves once the app is up |
| `AGNOGUARD_AUTO_API_SECONDS` | 120 | 10–900 | Length of the automatic API test |
| `AGNOGUARD_AUTO_PERF_USERS` | 10 | 1–20 | Users in the automatic performance test |
| `AGNOGUARD_AUTO_PERF_SECONDS` | 60 | 15–120 | Length of the automatic performance test |
| `AGNOGUARD_AUTO_UI_PAGES` | 15 | 1–50 | Pages the automatic UI test opens |
| `AGNOGUARD_AUTO_UI_JOURNEYS` | true | | AI journeys in the automatic UI test (uses the AI key; never submits forms) |
| `AGNOGUARD_AUTO_UI_JOURNEY_COUNT` | 3 | 1–5 | AI journeys in the automatic UI test |
| `AGNOGUARD_AUTO_SECURITY_SCAN` | true | | Run the source security scan automatically (needs Docker; first run downloads about 3.2 GB of scanners) |

| `AGNOGUARD_CHECK_TIMEOUT_MINUTES` | 90 | | Backstop limit for any one check; over it, the run is stopped (cancelled, never passed). Each tool has its own, shorter limits too |

Automatic runs never carry an approval. Values above the no-approval limits (20 users, 120 s) are refused, not run: heavier tests are started by hand from the Run dialog with the approval tick.

## Verdict and report

| Setting | Default | Allowed | What it does |
|---|---|---|---|
| `AGNOGUARD_POLICY_FAIL_SEVERITY` | high | critical, high, medium, low | A failed result at this severity or above makes the verdict FAIL |
| `AGNOGUARD_REPORT_PDF` | true | | Print each report as PDF too (browser container; needs Docker) |

See [reports.md](reports.md).

## Sign-in

| Setting | Default | What it does |
|---|---|---|
| `AGNOGUARD_SESSION_IDLE_HOURS` | 12 | Signed out after this many hours without use |
| `AGNOGUARD_SESSION_MAX_DAYS` | 7 | Signed out after this many days, whatever happens |
| `AGNOGUARD_COOKIE_SECURE` | false | Session cookie over HTTPS only. Turn on once AgnoGuard is served over HTTPS |

Users and roles are managed in the app (**Users**), not in `.env`. See [users-and-roles.md](users-and-roles.md).

## Advanced

| Setting | Default | What it does |
|---|---|---|
| `AGNOGUARD_DATABASE_URL` | (set by setup) | PostgreSQL connection, written by `python -m app.pgsetup`. Secret: contains the password. Empty = SQLite. See [database.md](database.md) |
| `AGNOGUARD_WORKER_THREADS` | 2 | Background jobs at the same time |
| `AGNOGUARD_DATA_DIR` | `backend/data` | Database, uploads, sandboxes, evidence |
| `AGNOGUARD_MAX_COMPRESSION_RATIO` | 200 | Zip-bomb guard |
| `AGNOGUARD_GITHUB_TIMEOUT_S` | 60 | GitHub request timeout |

## How it's shown and protected

- `GET /api/v1/settings/config` returns the non-secret values (the Settings page and the upload limit in Add product use it). Secrets are reported only as set / not set.
- `GET /api/v1/settings/ai` returns provider, model and a key hint (last 4 characters). `POST /api/v1/settings/ai/test` checks the key with the provider.
- Secrets are held as `SecretStr` in the backend, are never passed to test tools or sandboxes, and are redacted from logs and evidence.
- `backend/.env` is a plain-text file on your machine. Keep the machine's account private; don't copy the file into the repo or share it.

The frontend has its own small `frontend/.env` (`VITE_API_BASE_URL`, `VITE_ENABLE_SAMPLE_DATA`); it holds no secrets.

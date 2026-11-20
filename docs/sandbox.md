# Sandbox

The sandbox builds the product's app into a Docker image and runs it in a locked-down container, so API, performance and (later) UI and security checks have something real to test. It is the only place product code ever runs.

Code: `backend/app/sandbox/recipe.py` (how to build), `docker.py` (Docker CLI wrapper), `service.py` (lifecycle). UI: `frontend/src/features/products/SandboxCard.tsx`.

Requires Docker Desktop with the engine running. Verified with Docker 29.9.3 on Windows 11 (WSL 2).

## Lifecycle

```mermaid
stateDiagram-v2
  [*] --> building: start (auto or "Start")
  building --> starting: image built
  building --> failed: build failed / too slow / unsupported app
  starting --> running: app answers on a port
  starting --> failed: container exits / no answer in 120 s
  running --> stopped: "Stop" / 30 min limit / backend restart
  building --> stopped: "Stop" / product deleted
  starting --> stopped: "Stop" / product deleted
  failed --> building: "Retry"
  stopped --> building: "Start"
```

**Auto-start.** After analysis (and after a new assessment or removing a live URL), the sandbox starts by itself when all of these are true: the latest assessment has a check that needs a running app (UI, API, Performance, Deployment), no live URL is set, the app isn't a library or desktop app, and Docker is available. Turn this off with `AGNOGUARD_SANDBOX_AUTOSTART=false`.

**Not needed.** For desktop apps and libraries the API reports `sandbox.needed = false` and the card shows a grey "Not needed" with the reason, instead of a red failure.

## How the app is built

`recipe.plan()` reads files only.

**1. Find the app's folder.** Many repos keep the app in a subfolder (`backend/`, `My App/`). The source root is used if it has a `Dockerfile`, `package.json`, `requirements.txt`, `pyproject.toml`, `manage.py`, `index.php`, `artisan`, `composer.json`, a Python web entry (`= FastAPI(`, `= Flask(`, `import streamlit`) or `index.html`. Otherwise subfolders up to two levels deep are searched (skipping `tests`, `docs`, `node_modules`…). One match → that folder. Several → the one with a Dockerfile, else one named `backend`/`api`/`server`, else the first. Only an `index.html` subfolder → that static site. The chosen folder becomes the Docker build context, and the Sandbox card says "App found in '…'".

**2. Pick a recipe** for that folder, first match wins:

| Found | Recipe | Ports probed |
|---|---|---|
| `Dockerfile` | The repo's own Dockerfile | Its `EXPOSE` ports, then common ports |
| `package.json` with a `start` script | Generated: `node:<version>-alpine` (see "Language versions"), `npm ci` (or `npm install`), `npm run build` if present, `npm start`, user `node` | 3000 |
| `package.json` with `dev` + Vite / Next | Generated: dev server bound to `0.0.0.0:3000` | 3000 |
| Python with `app = FastAPI(` | `python -m uvicorn module:app --host 0.0.0.0 --port 8000` | 8000 |
| Python with `app = Flask(` | `python -m flask --app module:app run --host 0.0.0.0 --port 8000` | 8000 |
| Python importing `streamlit` | `python -m streamlit run file.py --server.port 8000 --server.address 0.0.0.0 --server.headless true` | 8000 |
| `manage.py` | `python manage.py migrate --noinput`, then `runserver 0.0.0.0:8000 --noreload`. If migrate fails the app still starts and the log says "AgnoGuard: migrate failed" | 8000 |
| Procfile `web:` | That command, inside the container only | 8000 |
| `index.php` (plain PHP, no framework) | `php:8.3.14-apache` with `mysqli` and `pdo_mysql`. MySQL is started when the code uses it ("MySQL started · PHP on Apache"); otherwise "PHP on Apache · no database started" | 80 |
| `artisan` (Laravel) | Not started: "Laravel apps aren't supported yet" | – |
| Only `index.html` (and no web server code) | Static site: `python -m http.server 8000` | 8000 |
| Python importing a GUI toolkit, no web entry | Not started: "Desktop app (opens a window) · no web server to test" | – |
| Python with no web entry | Not started: "No web server found in the Python code" | – |
| Only a compose file | "Compose apps aren't supported yet" | – |
| Anything else (Go, Java, Ruby…) | "Can't tell how to start this app" | – |

Python recipes run as user `app` (uid 10001).

**Language versions.** The version comes from the project; the Sandbox card shows it and where it was found (e.g. "Python 3.9 (runtime.txt)").

| Language | Read from, first match wins | Images (pinned) | Default |
|---|---|---|---|
| Python | `.python-version`, `runtime.txt`, `Pipfile` `python_version`, `pyproject.toml` `requires-python`, `setup.py` `python_requires` | `python:3.8.20` / `3.9.21` / `3.10.16` / `3.11.11` / `3.12.8` / `3.13.1-slim` | 3.12 |
| Node | `.nvmrc`, `.node-version`, `package.json` `volta.node`, `package.json` `engines.node` | `node:12.22.12` / `14.21.3` / `16.20.2` / `18.20.5` / `20.18.1` / `22.12.0-alpine` | 22 |

A range picks the newest allowed Python (`>=3.8,<3.11` → 3.10). A Node version that isn't pinned here gets the nearest higher one (`19` → 20); a minimum (`>=16`) or `lts/*` gets 22; LTS names work (`lts/gallium` → 16). Python 2 is refused: "Python 2 apps aren't supported".

**Compatibility mode.** If a Python build fails with a known old-package error (`use_2to3 is invalid`, `invalid command 'bdist_wheel'`, `No module named 'distutils'`, setuptools `Feature`, `six.ensure_str`), it is rebuilt once with Python 3.8, `setuptools<58`, `wheel<0.38`, `pip<24.1` and no build isolation. The card shows "Building in compatibility mode". The first log is kept as `build-first-try.log`. If that fails too: "Build failed · see logs (also in compatibility mode)".

**System packages.** The slim Python image has no compilers or `git`. When `requirements.txt` / `pyproject.toml` needs them, they're installed first: `git` for `git+https://…` requirements, `build-essential pkg-config default-libmysqlclient-dev` for `mysqlclient`, `build-essential libpq-dev` for `psycopg2` (not `-binary`).

**When a build fails**, the AI explains why on the Sandbox card ([ai-explanations.md](ai-explanations.md)).

**3. Python dependencies.** `requirements.txt` → `pip install -r`; an installable `pyproject.toml` → `pip install .`. **Neither** → packages are taken from the code's `import` lines: standard-library and the project's own modules are left out, and import names are mapped to their pip names where they differ (`dotenv` → `python-dotenv`, `flask_cors` → `flask-cors`, `google` → `google-generativeai`, `cv2` → `opencv-python-headless`, `PIL` → `pillow`, `sklearn` → `scikit-learn`, `yaml` → `pyyaml`, …). The Sandbox card says "No requirements.txt · packages taken from imports". A wrong guess shows up as a build failure in the logs; adding a `requirements.txt` to the repo fixes it.

**Apps that need secrets.** Nothing from your machine is passed into the container. Set the app's variables (e.g. `GEMINI_API_KEY`) on the product page under **App settings → Environment**; variables the code reads are suggested. They are written to a temporary `--env-file` (never on the command line), which is deleted as soon as the container has started. Changing a value shows "Restart it to apply". Secret values are hidden in the UI and redacted from logs.

## Databases next to the app

Started when the app needs one, before the app container:

| Database | Detected from | Image |
|---|---|---|
| PostgreSQL | `psycopg2`, `psycopg`, `asyncpg`, `pg8000`; npm `pg`, `postgres`, `pg-promise`; Django `ENGINE` with `postgresql` | `postgres:16.6-alpine` |
| MySQL | `mysqlclient`, `pymysql`, `mysql-connector-python`, `aiomysql`; npm `mysql`, `mysql2`; Django `ENGINE` with `mysql`; PHP `mysqli_connect`, `new mysqli`, `mysql:host=`, `mysql_connect(` | `mysql:8.4.3` |
| MongoDB | `pymongo`, `motor`, `mongoengine`, `djongo`; npm `mongodb`, `mongoose` | `mongo:7.0.16` |
| Redis | `redis`, `django-redis`, `aioredis`, `rq`; npm `redis`, `ioredis`, `bull`, `bullmq` | `redis:7.4.1-alpine` |

- **Same network as the app.** The app joins the first database container's network, so `localhost` works (as in most student and legacy code). That container publishes the app's ports on 127.0.0.1.
- **Sockets.** MySQL and Postgres share their socket folder with the app through a per-product Docker volume (never a host folder), so `localhost` socket connections (PHP mysqli, Django `HOST: ''`) work.
- **Names and users.** Taken from Django `DATABASES` or PHP connect calls when they are written as plain strings (e.g. `mysqli_connect("localhost","root","","shop")`); otherwise database `app`, user `postgres`/`root`, no password. Access needs no password inside the sandbox; nothing outside this PC can reach it.
- **Connection details for the app:** `DATABASE_URL`, `DB_HOST/PORT/NAME/USER/PASSWORD`, plus `POSTGRES_*`, `MYSQL_*`, `MONGODB_URI`/`MONGO_URL`/`MONGO_URI`, `REDIS_URL/HOST/PORT`. The owner's own **App settings** override them.
- **Data.** `.sql` files in the repo (not in `migrations/`, `node_modules/`, virtualenvs; up to 10 files, 20 MB) are loaded into MySQL or Postgres on first start.
- **Limits:** 512 MB, 0.5 CPU, 256 processes, `cap-drop ALL` + `CHOWN,SETUID,SETGID,DAC_OVERRIDE,FOWNER` (what the official entrypoints need to set up their data folder), `no-new-privileges`. Ready check: `pg_isready` / `mysqladmin ping` / `mongosh ping` / `redis-cli ping`, up to 300 s (`AGNOGUARD_SANDBOX_DB_READY_TIMEOUT_S`; MySQL skips loading time-zone tables to start faster); otherwise "MySQL didn't become ready · see logs".
- **Download.** A database image not yet on this machine is pulled first ("Downloading MySQL"), within the build time limit. Errors: "Downloading MySQL took too long", "MySQL couldn't be downloaded · see logs".
- **Data is thrown away** when the sandbox stops; every start begins from the dumps again.

**Never stuck.** Any unexpected error while building or starting marks the sandbox "failed" ("Something went wrong while starting · try again") and removes its containers; a Docker command that doesn't answer becomes a clear failure, not an endless "Starting".

Common ports probed in addition: 3000, 8000, 8080, 5000, 80, 4200, 5173 (max 8). The first port that gives **any** HTTP response is used (a 404 at `/` still means the app is up).

Generated Dockerfiles live in `data/sandbox/<product>/`, outside the source folder, with a `Dockerfile.dockerignore` next to them (`.git`, `node_modules`, `.env*`, virtualenvs, build output). The product's source folder is never modified.

Start commands taken from discovery are checked before use: `uvicorn` targets must look like `module.path:app`; anything else is refused ("Can't read the app's start command").

## Container limits

Every container is started by `docker.run_args()` with:

| Flag | Value | Why |
|---|---|---|
| `--memory` / `--memory-swap` | 1 GB / 1 GB | No memory blow-up, no swap |
| `--cpus` | 1.0 | Leave the machine usable |
| `--pids-limit` | 256 | Stops fork bombs |
| `--cap-drop ALL` + `--cap-add CHOWN,SETUID,SETGID,NET_BIND_SERVICE` | | Only what common servers need to start |
| `--security-opt no-new-privileges` | | No privilege escalation via setuid binaries |
| `--publish 127.0.0.1::<port>` | random host port | Reachable from this PC only, not from the network. With a database, the database container publishes and the app uses `--network container:<db>` |
| `--restart no` | | A crashed app stays down |
| Labels `agnoguard.sandbox=<product>`, `agnoguard.instance=<id>` | | Cleanup finds exactly our containers |
| No host folders, no `--privileged`, no host network, no Docker socket. Only mount: the database socket volume | | The app can't touch the host |
| Env: `PORT`/`HOST`, database details, the owner's App settings (`--env-file`) | | No host secrets go in |

These were confirmed on a real container with `docker inspect` (Memory 1073741824, NanoCpus 1000000000, PidsLimit 256, CapDrop ALL, no mounts, port bound to 127.0.0.1, user `app`).

Build limits: 15 minutes (`AGNOGUARD_SANDBOX_BUILD_TIMEOUT_S`), `--pull` for fresh base images. Health wait: 120 s. Lifetime: 30 minutes (`AGNOGUARD_SANDBOX_TTL_MINUTES`), checked every 30 s.

## Cleanup

| Event | What is removed |
|---|---|
| Stop / time limit | App and database containers, socket volume and database data (image kept, so a restart is quick) |
| Product deleted | All of the above, image (`agnoguard/<product>:latest`), build folder |
| Product deleted while building | The build notices within ~1 s, never starts a container, the job ends as cancelled |
| Backend start | All containers labelled with **this** installation's instance id; sandboxes marked "Stopped by restart" |

The instance id is a hash of the data folder, so a test run (with its own temporary data folder) never removes your real sandboxes.

## Logs

"Logs" on the Sandbox card shows the build log and the app's output (last 300 lines), with secrets redacted, as plain text (`X-Content-Type-Options: nosniff`). Endpoint: `GET /products/{id}/sandbox/logs`.

## Docker on Windows: what was needed

Docker is called with a minimal environment (no secrets). Two variables had to be added for Docker itself: `ProgramFiles`/`ProgramData` (to find the `buildx` plugin) and the CLI's own folder on `PATH` (to find `docker-credential-desktop`). Without them builds fail with "buildx component is missing" or "docker-credential-desktop not found".

## Known gaps

- The app can reach the internet while it runs (default bridge network). Blocking egress needs the test tools moved into the sandbox network.
- Compose files aren't read: only the databases above are started, not other services (queues, search, other apps).
- Only Node, Python, plain PHP and static sites are generated; other stacks need their own Dockerfile.
- Database credentials read from env vars or config AgnoGuard can't parse fall back to defaults.
- Django fixtures (sample data) aren't loaded.
- Desktop programs can't be tested (they have no web interface to send requests to).

## API

| Call | Purpose |
|---|---|
| `POST /products/{id}/sandbox` | Start (or restart) |
| `DELETE /products/{id}/sandbox` | Stop |
| `GET /products/{id}/sandbox/logs` | Build + app logs (plain text) |
| `GET /products/{id}` → `sandbox` | `available`, `needed`, `status`, `detail`, `recipe` (`dockerfile`/`node`/`python`/`php`/`static`), `url`, `startedAt`, `expiresAt` |

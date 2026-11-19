# Product intake and discovery

Intake gets the product's source onto disk safely. Discovery reads it to learn what the product is. Neither ever runs product code.

Code: `backend/app/products/intake.py`, `discovery.py`, `service.py` (job handlers), `backend/app/api/products.py`.

## GitHub

### Links that work

The backend accepts the links people actually paste. All of these mean the same repository:

| Pasted | Read as |
|---|---|
| `https://github.com/owner/repo` | default branch |
| `github.com/owner/repo` | default branch (https is added) |
| `http://www.github.com/owner/repo/` | default branch |
| `https://github.com/owner/repo.git` | default branch |
| `git@github.com:owner/repo.git` | default branch |
| `https://github.com/owner/repo?tab=readme#setup` | default branch (query and fragment ignored) |
| `https://github.com/owner/repo/issues/3` | default branch (extra pages ignored) |
| `https://github.com/owner/repo/tree/dev` | branch `dev` |
| `https://github.com/owner/repo/tree/main/services/api` | branch `main`, folder `services/api` |
| `https://github.com/owner/repo/blob/main/src/app.py` | branch `main`, folder `src` |

Rejected: other hosts (`gitlab.com`, `github.com.evil.com`), credentials or ports in the URL, `..` in paths.

### How the branch is found

1. Ask the GitHub API for the repository. 404 → "Repository not found". **Private repos** work when `AGNOGUARD_GITHUB_TOKEN` is set in `backend/.env` ([configuration.md](configuration.md)); an invalid token gives "The GitHub token in backend/.env is invalid or expired".
2. Check it has commits. An empty repository → **"This repository is empty. Push some code to it first."** (GitHub still reports `main` as the default branch of an empty repo, so before this check users saw a confusing "branch not found".)
3. No branch in the link → use the repository's **default branch**, whatever it is called (`main`, `master`, `develop`…). Nothing is guessed.
4. Branch in the link → `/tree/a/b/c` could be branch `a` + folder `b/c`, or branch `a/b` + folder `c`. The backend tries the longest name first and takes the first that exists as a branch, tag or commit.
5. Nothing matches → **"Branch 'x' not found. Branches: main, dev."**
6. Download the archive (`/zipball/<ref>`), max 200 MB, streaming, size counted as it arrives.
7. If the link pointed at a folder, only that folder is analysed.

GitHub allows 60 unauthenticated API calls per hour per IP (5000 with a token). When that runs out: **"GitHub's hourly download limit was reached. Try again after HH:MM."**

Redirects are only followed to `github.com`, `api.github.com` and `codeload.github.com`.

## ZIP upload

- `.zip` only, up to 200 MB by default (`AGNOGUARD_MAX_UPLOAD_MB` in `backend/.env`; the Add product dialog reads the same value). Size is counted while streaming, not trusted from headers.
- Extracted entry by entry with these checks:

| Check | Why |
|---|---|
| No absolute paths, no `..` | Path traversal |
| Symlinks skipped | Escaping the folder |
| Windows device names skipped (`con`, `nul`…) | Breaking the file system |
| Max 50,000 files, max 1 GB extracted | Resource exhaustion |
| Compression ratio max 200:1 on large files | Zip bombs |
| Bytes counted while writing | Archives that lie about sizes |

- A single top-level folder is unwrapped, so `repo-main/…` becomes the source root.

## Discovery

`discovery.analyze(root)` walks the source (skipping `node_modules`, `.git`, `venv`, `dist` and similar) and returns:

| Field | How |
|---|---|
| `languages` | File extensions, top 8 with percentages |
| `frameworks` | `package.json` dependencies (React, Next.js, Express, NestJS…), Python requirements/pyproject **and Python `import` lines** (FastAPI, Flask, Django, Streamlit…; GUI toolkits Tkinter, PyQt, PySide, Pygame, Kivy, wxPython), Maven/Gradle (Spring Boot), Go modules, Gemfile, composer.json, .csproj |
| `applicationType` | `full-stack`, `web-frontend`, `backend-api`, `desktop`, `library` or `unknown` (rules below) |
| `startCommands` | npm `start`/`dev`/`serve` scripts, `manage.py`, `uvicorn module:app` (from `FastAPI(` in code), `flask --app module run` (from `Flask(` in code), `streamlit run file.py`, Procfile `web:` |
| `dependencies.python` | From requirements/pyproject, plus third-party modules imported in the code (standard library and the project's own modules left out) |
| `apiSpecs` | Files named like `openapi*.json/yaml` or `swagger*` that parse as OpenAPI/Swagger, with operation counts |
| `runtimeApiSpec` | `/openapi.json` for FastAPI apps (served by the running app) |
| `testConfigs` | Playwright, Cypress, Jest, Vitest, pytest, Locust, Karma, PHPUnit config files |
| `containerFiles` | `Dockerfile`, `compose.yaml`, `docker-compose.yml` |

Limits: 50,000 files scanned; files over 2 MB are not read.

### Application type rules

| Type | When | Example |
|---|---|---|
| `desktop` | Only a GUI toolkit (Tkinter, PyQt…), no web framework | A Tkinter banking program: opens a window, has no web server |
| `full-stack` | Frontend + backend frameworks, a full-stack framework (Next.js, Nuxt, Rails, Laravel), a plain PHP site (`index.php`), or a backend that ships HTML (`index.html`, e.g. Flask templates) | Flask app with `templates/index.html`; a PHP shop |
| `web-frontend` | Frontend framework only, or plain HTML | React + Vite, a static site |
| `backend-api` | Backend framework, no HTML | FastAPI service |
| `library` | Files but no recognised app framework | Scripts, packages, notebooks |
| `unknown` | No files | – |

Desktop apps and libraries have no web server, so UI, API, performance and deployment checks are skipped for them with that reason ([assessments.md](assessments.md)), and no sandbox is started.

Discovery feeds the sandbox recipe ([sandbox.md](sandbox.md)) and the checks ([assessments.md](assessments.md)): for example a `library` gets its app checks skipped.

## Re-analyse

"Re-analyse" re-runs discovery on the stored source (no new download). To fetch new commits, add the product again.

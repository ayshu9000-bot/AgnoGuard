# User guide: testing a product

For anyone using AgnoGuard. How to add a product, what you'll see on screen, and what to do when something doesn't move.

## Before you start

- AgnoGuard is open at http://localhost:5173 (double-click `start-agnoguard.cmd`).
- **Sign in.** The very first time, create the admin account (name, email, password). Admins add everyone else under **Users**. Viewers can look but not change anything: [users-and-roles.md](users-and-roles.md).
- **Docker Desktop is running** (whale icon in the taskbar, "Engine running"). Without it AgnoGuard can analyse code but can't run the app, so no tests can run.

The menu has four items: **Home** (latest result per product), **Products**, **Users** (admins) and **Settings**. The workflow in three steps: [workflow.md](workflow.md).

## 1. Add the product

**Home or Products → Add product.** Three short steps:

| Step | You enter | Tips |
|---|---|---|
| Source | A GitHub link, or a ZIP file (max 200 MB) | Public repos only. Any link form works: `github.com/owner/repo`, a branch link, or a folder link (only that folder is checked). |
| Checks | Full assessment · Testing · Security · Deployment readiness | Testing = UI, API and performance. Not sure? Pick Full assessment. |
| Owner | The email that gets the report | The report is built today; emailing it is coming in a later update. |

Click **Add product**. You land on the product page.

## 2. Watch it run

Everything from here happens by itself. The **Assessment** card shows:

- **a message line at the top**: what is happening now, or what you need to do. Always read this first.
- **six steps**: Fetch → Analyse → Build → Run checks → Report → Email.
- **one row per check** (UI, API, Performance, Security, Deployment) with its state.

| Step | What AgnoGuard does | Typical time |
|---|---|---|
| Fetch | Downloads the repo or unpacks the ZIP | seconds |
| Analyse | Reads the code: languages, frameworks, how to start it, API specs | seconds |
| Build | Builds the app into a container and starts it (the **Sandbox** card on the right shows progress and the app's local address) | 10 s – 3 min (first build of a stack is slowest) |
| Run checks | Starts the checks one after another: API, then UI, then Performance | API up to 2 min, UI up to 3 min (first UI run also downloads the browser, ~2 GB), Performance 1 min |
| Report | When every check has finished: the verdict (**PASS**, **FAIL** or **INCONCLUSIVE**, from fixed rules) and a report in HTML and PDF | seconds (first PDF downloads the browser if no UI run did) |
| Email | Coming in a later update | – |

Automatic runs only use safe settings: API tests send read-only requests, performance tests use normal load (10 users, 1 minute). Anything stronger (sending POST/DELETE requests, heavy load) only runs when **you** click **Run** and tick the approval box.

The page refreshes by itself while something is running.

## 3. Read the results

- **Test runs** lists every run. Click one to open it.
- A run page shows the numbers at the top, then **Issues** (only problems) or **All**. Click a row for what happened, what was expected, what came back, and how to reproduce it.
- A UI run has a screenshot inside each page's row.
- **Evidence** at the bottom: the tool's raw reports, with a fingerprint (SHA-256) so they can't be changed unnoticed.
- **Run again** on a check row repeats it, with your own settings. The report is built again afterwards.

### The report

- The **Report** row on the Assessment card shows the verdict, why, and **HTML** / **PDF** links.
- **FAIL**: a problem at high severity or above was found. **INCONCLUSIVE**: something couldn't be tested (blocked, tool error, never ran). **PASS**: every check that applies passed.
- Don't want to wait for a check? **Finish now** stops it and builds the report; what didn't run is listed as not tested.
- **Rebuild** makes a new version from the current results.
- Rules in detail: [reports.md](reports.md).

## When it doesn't move: what to do

Read the message line on the Assessment card first: it names the problem. This table covers each case:

| You see | Why | What to do |
|---|---|---|
| "Docker not installed" / "Docker not running" (Build blocked) | AgnoGuard can't reach Docker | Start Docker Desktop, wait for "Engine running", click **Start** on the Sandbox card |
| "The sandbox isn't running (Stopped by restart)" | AgnoGuard was restarted (every run of `start-agnoguard.cmd` restarts it) | Click **Start** on the Sandbox card |
| "The sandbox isn't running (Stopped after time limit)" | A sandbox runs for 30 minutes, then stops to free the machine | Click **Start** |
| "The app couldn't be started: Build failed · see logs" | The app didn't build (missing package, error in the code, wrong guess of dependencies) | Sandbox card → **Logs**: the last lines say why. Often fixed by adding a `requirements.txt` / `package-lock.json` to the repo, then **Re-analyse** and **Retry** |
| "…App didn't respond" | It built, but nothing answered on a web port within 2 minutes (crashed at start, often a missing secret key) | **Logs** → look for the error at the end; add missing keys in **App settings** |
| "MySQL didn't become ready · see logs" (or PostgreSQL…) | The database next to the app didn't start, often a broken `.sql` dump | **Logs** show the database's output |
| "Can't tell how to start this app" / "…not supported yet" | A stack AgnoGuard can't build yet (Go, Java, Ruby, Laravel, compose files) | Add a `Dockerfile` to the repo, or run the app yourself and use **Live URL** |
| "Nothing to test here: Desktop app · no web server" | It's a desktop program (opens a window) or a code library. There's no website or API to send requests to. | Nothing. The Security check still works on it (it scans the code) |
| API check "blocked · No API spec found" | The app doesn't publish an OpenAPI description, so there's no list of endpoints to test | Normal for Flask/PHP sites without one. Performance still runs. Add an OpenAPI spec to test the API |
| "Couldn't get the source: This repository is empty" | Nothing has been pushed to the repo | Push the code, add the product again |
| "Branch 'x' not found. Branches: …" | The link points to a branch that doesn't exist | Use one of the listed branches |
| "GitHub's hourly download limit was reached" | GitHub allows 60 downloads per hour without a login | Wait until the time shown |
| A check stays "Waiting" | It's waiting for analysis or the sandbox | Watch the Sandbox card; if it stops, see the rows above |
| Deployment "Needs sandbox or live URL" | The check reads the running app | Start the sandbox or add a Live URL |

## Test an app that's already running

Instead of building, point AgnoGuard at an app you run yourself (for example on staging): **Live URL → Add URL**, enter the address, choose the environment, tick "I'm allowed to test this app", **Save**. Checks start against that address. Production addresses are refused for testing.

## Things to know

- **Secret keys:** apps get none from your machine. Add them on the product page under **App settings → Environment** (for example `GEMINI_API_KEY`; keys the code reads are suggested), then restart the sandbox. Secret values are never shown again.
- **Logins:** for APIs behind a login, add the header under **App settings → Test login** (for example `Authorization: Bearer …`). Every test request sends it.
- **Databases** (PostgreSQL, MySQL, MongoDB, Redis) are started next to the app when it uses them; `.sql` files in the repo are loaded. Their data is reset each time the sandbox starts.
- **Versions:** the Python or Node version is read from the project (`runtime.txt`, `.nvmrc`, `engines`…). Old Python projects are retried once in compatibility mode.
- To check new commits, add the product again (Re-analyse re-reads the code already downloaded).

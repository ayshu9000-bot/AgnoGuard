# Workflow

Three steps. The Home page shows the same three.

| Step | You | AgnoGuard |
|---|---|---|
| **1 · Add** | GitHub link or ZIP, the checks, the owner's email | Fetches and analyses the source. Nothing runs yet |
| **2 · Check** | Nothing. Approve only what changes data (form submits, POST requests, heavy load) | Builds the app in a sandbox with no internet, runs the checks one at a time |
| **3 · Report** | Open the HTML or PDF. **Finish now** to end early | Fixed rules give **PASS**, **FAIL** or **INCONCLUSIVE**, with evidence. Email: next phase |

**Menu:** Home · Products · Users (admin) · Settings. Home lists the latest result per product. A product page has the assessment and runs first, setup (sandbox, live URL, app settings) beside it.

Details below. Walkthrough and troubleshooting: [user-guide.md](user-guide.md).

```mermaid
flowchart TD
  A["1 · Add product<br/>GitHub link or ZIP"] --> B["2 · Choose type<br/>Full · Testing · Security · Deployment"]
  B --> C["3 · Owner email"]
  C --> D["Fetch<br/>download or unzip"]
  D --> E["Analyse<br/>static discovery"]
  E --> F{"Live URL set?"}
  F -- yes --> H
  F -- no --> G["Build sandbox<br/>Docker image + container"]
  G --> H["Run checks<br/>API · UI · Performance · Deployment · Security"]
  H --> I["Verdict + report<br/>fixed rules · HTML + PDF"]
  I --> J["Email owner<br/>planned · Phase 12"]
```

## Step by step

| # | Step | What happens | Where it shows |
|---|---|---|---|
| 1 | Add product | GitHub link (any common form) or a ZIP up to 200 MB. Name is optional for GitHub. | Add product dialog, step "Source" |
| 2 | Choose checks | One of four cards. The type decides which checks are created (see [assessments.md](assessments.md)). | Step "Checks" |
| 3 | Owner | Email the report goes to. | Step "Owner" |
| 4 | Fetch | GitHub: the default branch (or the linked branch/folder) is downloaded as a ZIP. ZIP: the upload is extracted safely. | Product badge "Downloading" / "Extracting"; step **Fetch** |
| 5 | Analyse | Languages, frameworks, start commands, API specs, test configs, containers. No code runs. | Badge "Analysing"; step **Analyse**; Stack and Detected cards |
| 6 | Build | If the type needs a running app and no live URL is set, the sandbox starts by itself. | Sandbox card; step **Build** |
| 7 | Run checks | **Automatic:** as soon as the app can be reached (sandbox running or a live URL saved), checks start one at a time, API first, then Performance, with safe defaults (API read-only for 2 min; performance 10 users for 1 min). Each check runs automatically once per assessment. "Run again" on a row opens its settings for a manual run (that's where approvals for state-changing requests or high load are given). | Assessment card rows; run page |
| 8 | Report | When every check has finished (or the build failed), fixed rules give **PASS**, **FAIL** or **INCONCLUSIVE** and an HTML + PDF report is built. **Finish now** ends early; unrun checks are "not tested". See [reports.md](reports.md). | Step **Report**; report row on the Assessment card |
| 9 | Email | Not built yet (Phase 12). Shown as pending. | Step **Email** |

## Using an app that is already running

The **Live URL** card (optional) points tests at an app you already run, for example on staging. You must tick "I'm allowed to test this app". With a live URL set, the Build step is skipped. Production URLs are accepted for reference but no test can run against them.

## The message line

The Assessment card always starts with one sentence saying what is happening or what to do (`assessment.next` in the API, computed in `assessments._next()` from the same data as everything else). In order of priority:

| Situation | Message (tone) |
|---|---|
| Source being prepared | "Downloading the source…" (info) |
| Source failed | "Couldn't get the source: … Fix the repository or link, then add the product again." (danger) |
| A check running | "Running the API check. This page updates by itself." (info) |
| Report being built | "Building the report…" (info) |
| Report built | The verdict and its first reason, e.g. "FAIL. API failed: 2 findings at high or above." (danger / warning / success). Replaces the rows below once a current report exists, except a failed build, which keeps its own message (the report row still shows the verdict) |
| Report failed | "The report couldn't be built. Click Rebuild." (danger) |
| Sandbox building | "Building and starting the app in the sandbox. Checks start by themselves when it's ready." (info) |
| Checks ready but not started | "Ready: click Run on …" (info) |
| Build failed | "The app couldn't be started: … Open Logs on the Sandbox card, or add a Live URL." (danger) |
| Docker missing / not running | "Docker not running. Start Docker Desktop, then click Start on the Sandbox card. Or add a Live URL." (warning) |
| Sandbox stopped | "The sandbox isn't running (Stopped by restart). Click Start on the Sandbox card to continue." (warning) |
| A tool error | "The … check hit a tool error. Open the run for details, then run it again." (danger) |
| Everything skipped | "Nothing to test here: Desktop app · no web server." (warning) |
| All runnable checks finished | "Ready: click Run on Security." when only the source scan is left (turned off with `AGNOGUARD_AUTO_SECURITY_SCAN=false`); otherwise "Finished the checks that can run. Open each run below for results." (success), plus "Deployment is not available yet." if chosen |

## Statuses you will see

### Product

| Status | Meaning |
|---|---|
| Queued | Waiting for a worker |
| Downloading / Extracting / Analysing | Intake in progress |
| Ready | Source analysed |
| Failed | The message says why (empty repo, branch not found, unsafe archive…) |

### Sandbox

| Status | Meaning |
|---|---|
| Not needed | Desktop app or library: there is no web server to run |
| Not started | Nothing built yet (or Docker not available: the card says so) |
| Building | `docker build` running |
| Starting | Container started; waiting for the app to answer |
| Running | The app answers; its local URL is shown. Stops by itself after 30 minutes. |
| Failed | Build failed, app crashed or never answered, or the app type isn't supported. "Logs" shows why. |
| Stopped | Stopped by you, by the time limit, or by a backend restart |

### Assessment steps

`pending` (not reached) · `active` (in progress) · `done` · `failed` · `blocked` (cannot continue; the detail says why) · `skipped` (not needed, e.g. Build when a live URL is used).

### Checks

| State | Meaning |
|---|---|
| Waiting | Waiting for analysis or for the sandbox |
| Ready | Can run now: **Run** is shown |
| Running | A test run is in progress |
| Done | The last run finished. Its results decide pass or fail, not this label. |
| Error | The last run's tool failed |
| Blocked | Can't run; the reason is shown (no sandbox or live URL, production, not available yet) |
| Skipped | Doesn't apply (for example UI testing on an API-only service) |

A check is never shown as passed because it couldn't run. Blocked, skipped and errored checks stay visible.

## Who does what

| Action | Who decides |
|---|---|
| Which checks exist | The assessment type the user picks |
| Whether a check can run | The backend (capabilities, target, environment) |
| State-changing API requests, high load | The user, through an explicit approval tick; the backend refuses without it |
| Pass or fail per result | The tool's findings against fixed thresholds |
| Overall verdict | Fixed policy rules ([reports.md](reports.md)). AI never decides it. |
| Ending an assessment early | The user, with **Finish now** |

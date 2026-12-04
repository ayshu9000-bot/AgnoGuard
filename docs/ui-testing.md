# UI testing (browser + AI journeys)

The UI check opens the app in a real browser in two parts:
1. **Page crawl:** visits the app's pages by following links, and reports pages that break.
2. **AI journeys:** the AI model (the key in `backend/.env`, e.g. OpenRouter) uses the app like a visitor: search, open a product, fill in a form, and so on. Forms are sent only with approval.

Tool: **Playwright 1.49.1** (Chromium), in the local image `agnoguard/ui-browser:1.49.1`. It is built once from Microsoft's `mcr.microsoft.com/playwright/python:v1.49.1-jammy` (pinned by digest), adding the matching `playwright==1.49.1` Python package, which that image doesn't include.

Code:
- `backend/app/testing/adapters/ui_adapter.py`: runs the container and turns its output into results.
- `ui_crawler.py`: runs **inside** the container; does the crawl and carries out journey steps.
- `ui_journeys.py`: the AI side; plans journeys and checks every step.
- UI: `RunUiTestDialog.tsx`, `TestRunPage.tsx`.

We use our own step loop, not the Browser Use library. With Browser Use, the AI key would sit inside the container next to untrusted pages, and the AI's actions would go to the browser unchecked. Here the key stays in the backend, and every step goes through AgnoGuard first.

## Where the browser runs

Never on the host. Pages run the product's own JavaScript, so the browser runs in its own container:

- no mounts, `--cap-drop ALL`, `no-new-privileges`, non-root user `pwuser`;
- 1 GB memory, 1 CPU, 512 processes, 256 MB shared memory;
- the script and its settings are copied in with `docker cp`, and the results are copied out the same way;
- journey steps arrive on its stdin, one at a time;
- the container is removed afterwards.

**Sandbox target:** the browser joins the sandbox's network (`--network container:<sandbox>`) and opens `http://localhost:<port>`, just as the app sees itself. Addresses in the saved results are changed back to the app's public URL.
**Live URL:** `localhost` / `127.0.0.1` become `host.docker.internal` (Docker Desktop). On Production targets the crawl runs read-only and only when started by hand; form submits (journeys with approval) are refused.

The image (about 2 GB) is downloaded and built the first time a UI test runs. The run shows "Downloading the browser (first run only)" while that happens.

## The network guard (both parts)

Inside the browser, in plain code: requests that can change data (POST, PUT, PATCH, DELETE, …) are **stopped** unless the run was approved to submit forms. Even with approval, they may go only to the app itself.

Requests the guard stops are listed under **Requests stopped** (crawl) or in the journey's details. They are never counted as app failures. During journeys, the browser also can't navigate to another site.

## Part 1: page crawl

Starting at the start path (default `/`), it visits pages breadth-first:

- **Same site only.** Links to other sites are counted, not opened.
- **Skips links that look like they change data:** logout, sign-out, delete, remove, unsubscribe, reset, cancel, … They are listed under **Links not opened**.
- **Skips file downloads:** pdf, zip, images, …
- **Never submits forms.**
- Dismisses dialogs, closes pop-ups and blocks service workers.
- **Test login** headers (from App settings) are sent only to the app itself, never to other sites.

For each page it records the HTTP status, load time, title, uncaught JavaScript errors, console errors, failed requests and a screenshot.

## Part 2: AI journeys

1. **Plan.** The AI gets the app type from discovery, the pages the crawl found and the start page's elements. It suggests up to 3 journeys, each with a goal and a start page (off-site start pages are reset to `/`, duplicates dropped). Or you type your own journeys in the Run dialog, one per line, and no planning is done.
2. **Steps.** For each step the AI gets the goal, the steps so far and the current page: numbered elements plus up to 1500 characters of text. It replies with one step: `click`, `fill`, `select`, `back`, `done`, `stuck` or `needs-approval`.
3. **Checks before the browser does anything:**
   - the element must exist on the page;
   - `fill` only works on text fields, and the text is capped at 200 characters;
   - clicking a form's submit button without approval ends the journey as "needs approval", and the click is never sent;
   - replies the AI garbles are skipped, and they still count as steps.
4. **Checks inside the browser:** no data-changing or off-site links, real fields only, and the network guard.

**What the AI sees:** page text and element lists, after the product's secrets and test-login values are removed. It never sees screenshots or the key. Page content is untrusted, so the AI is told never to follow instructions in it. Even if a page tricks it, the guards above still apply.

**Cost:** one AI call to plan, then one per step. The defaults are 3 journeys of up to 10 steps, so at most about 31 short calls. No key in `backend/.env` → **AI journeys · skipped**, and the crawl still runs.

## Limits

| Setting | Default | Range |
|---|---|---|
| Pages | 15 | 1–50 |
| Link depth | 3 | 0–5 |
| Crawl time | 180 s | 30–600 s |
| Per page load or click | 20 s | 5–60 s |
| Journeys | 3 | 1–5 |
| Steps per journey | 10 | 3–20 |
| Journey time (all journeys) | 300 s | 60–900 s |
| Your own journeys | – | up to 5, 200 characters each |
| Form submits | off | on only with approval |

The backend enforces these (`UiTestOptions`).
- **Run dialog:** pages, start page, AI journeys on/off, your own journeys, and **Allow form submits**. That last one also needs the approval tick; without it the run is refused with "Approval required to submit forms."
- **Automatic runs:** `AGNOGUARD_AUTO_UI_PAGES`, `AGNOGUARD_AUTO_UI_JOURNEYS` and `AGNOGUARD_AUTO_UI_JOURNEY_COUNT`. They never submit forms.

## Results

**One result per page (crawl):**

| Problem | Severity | Code |
|---|---|---|
| Page didn't load | high | UI-LOAD |
| HTTP 5xx | high | UI-HTTP |
| HTTP 4xx | medium | UI-HTTP |
| Uncaught JavaScript error | medium | UI-JS |
| Failed request to the app (5xx) | medium | UI-REQ |
| Failed request to the app (other) | low | UI-REQ |
| Console error | low | UI-CONSOLE |

Failed requests to other sites (CDNs, analytics) are listed but don't fail the page.

**One result per journey (`Journey: <name>`).** The AI doesn't decide failures:

| Outcome | Status |
|---|---|
| The browser saw problems during the journey (same rules and codes as the table above) | failed |
| No problems and the AI says the goal was reached | passed |
| The AI was stuck, a limit was hit, or the AI couldn't be used | inconclusive |
| Stopped before submitting a form without approval | inconclusive · UI-APPROVAL |
| The browser couldn't continue | error |

Each journey shows its goal and numbered steps (what was clicked or typed, and where it led), and the details of any problems. It has a screenshot after every step; the last one is shown in the result.

**Extra results, never counted as passes:**
- **Forms** · skipped: forms the crawl found.
- **Links not opened** · skipped: the data-changing links.
- **Requests stopped** · skipped: data-changing requests the guard stopped during the crawl.
- **Pages not visited** · inconclusive: the page or time limit was hit before every page was opened.
- **AI journeys** · skipped (no key) or inconclusive (no usable plan, AI error).

If the browser opens no pages at all, the run ends as an **error**. If Docker isn't available or the app doesn't answer, the run is **blocked**.

**Summary:** pages, broken pages, JS errors, failed requests, journeys passed, and the AI model used.
**Evidence** (redacted, with SHA-256):
- the screenshots (stored only if they really are PNGs, at most 5 MB each);
- `ui-results.json` with the pages visited;
- `ui-journeys.json` with every journey step.

## Verified

- **Unit tests** (`tests/test_ui_adapter.py`):
  - the limits;
  - the result rules: other sites not counted, untested things never pass;
  - only real PNGs are stored;
  - the browser container's lockdown, and live `localhost` rewriting;
  - journeys: a submit click without approval never reaches the browser; with approval a 500 fails the journey even though the AI said "done"; unknown elements and garbled replies are skipped; AI errors and step limits are inconclusive; plans are validated.
- **Real end to end** (`test_real_browser_against_a_real_sandbox`): a small Flask shop is built in the sandbox and checked by the real browser container.
  - Crawl: the 500 page is flagged high and the JavaScript error is flagged `UI-JS`. The logout link isn't opened, the form isn't sent, external links aren't followed, the screenshots are real PNGs, and the report shows the public URL.
  - Journeys, with a scripted stand-in for the AI: without approval the order form never reaches the app, as the app's own log shows. With approval it does, and the app's 500 fails the journey.
- **Live AI** (`test_live_ai_journeys`, runs only with `AGNOGUARD_TEST_LIVE_AI=1`): the real OpenRouter model planned 2 journeys on the shop.
  - "View about page" passed.
  - "Search for product": the AI filled the field and then tried to click Buy. AgnoGuard stopped it ("needs approval"), and the app never received the form.

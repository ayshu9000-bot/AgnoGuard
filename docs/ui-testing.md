# UI testing (browser)

The UI check opens the app in a real browser, visits its pages by following links, and reports pages that break.

Tool: **Playwright 1.49.1** (Chromium), in the local image `agnoguard/ui-browser:1.49.1`. It is built once from Microsoft's `mcr.microsoft.com/playwright/python:v1.49.1-jammy` (pinned by digest), adding the matching `playwright==1.49.1` Python package, which that image doesn't include. Code: `backend/app/testing/adapters/ui_adapter.py` (runs the container, turns output into results) and `ui_crawler.py` (runs **inside** the container). UI: `RunUiTestDialog.tsx`, `TestRunPage.tsx`.

This is step 7a: a fixed crawl, with no AI and no form filling. Step 7b adds AI-driven user journeys (log in, add to cart, …) with approval before any form is submitted.

## Where the browser runs

Never on the host. Pages run the product's own JavaScript, so the browser runs in its own container:

- no mounts, `--cap-drop ALL`, `no-new-privileges`, non-root user `pwuser`;
- 1 GB memory, 1 CPU, 512 processes, 256 MB shared memory;
- the script and its settings are copied in with `docker cp`, and the results are copied out the same way; the container is removed afterwards.

**Sandbox target:** the browser joins the sandbox's network (`--network container:<sandbox>`) and opens `http://localhost:<port>`, just as the app sees itself. Addresses in the saved results are changed back to the app's public URL.
**Live URL:** `localhost` / `127.0.0.1` become `host.docker.internal` (Docker Desktop). Production targets are refused before a run is created.

The image (about 2 GB) is downloaded and built the first time a UI test runs. The run shows "Downloading the browser (first run only)" while that happens.

## What it does

Starting at the start path (default `/`), it visits pages breadth-first:

- **Same site only.** Links to other sites are counted, not opened.
- **Skips links that look like they change data:** logout, sign-out, delete, remove, unsubscribe, reset, cancel, … They are listed under **Links not opened**.
- **Skips file downloads:** pdf, zip, images, …
- **Never submits forms.** They are counted and reported as **Forms · skipped**.
- Dismisses dialogs, closes pop-ups and blocks service workers.
- **Test login** headers (from App settings) are sent only to the app itself, never to other sites.

For each page it records the HTTP status, load time, title, uncaught JavaScript errors, console errors, failed requests and a screenshot.

## Limits

| Setting | Default | Range |
|---|---|---|
| Pages | 15 | 1–50 |
| Link depth | 3 | 0–5 |
| Whole run | 180 s | 30–600 s |
| Per page | 20 s | 5–60 s |

The backend enforces these (`UiTestOptions`). The dialog offers 5, 15, 30 or 50 pages and a start path. Automatic runs use `AGNOGUARD_AUTO_UI_PAGES`.

## Results

One result per page:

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

Extra results, never counted as passes:
- **Forms** · skipped: the forms that were found.
- **Links not opened** · skipped: the data-changing links.
- **Pages not visited** · inconclusive: the page or time limit was hit before every page was opened.

If the browser opens no pages at all, the run ends as an **error**. If Docker isn't available or the app doesn't answer, the run is **blocked**.

Summary: pages, broken pages, JS errors, failed requests and forms. Evidence: one screenshot per page (stored only if it really is a PNG, at most 5 MB) and `ui-results.json` with the pages visited (redacted, with SHA-256).

## Verified

- Unit tests (`tests/test_ui_adapter.py`): limits, result rules (other sites not counted, untested things never pass), only real PNGs stored, the browser container's lockdown, live `localhost` rewriting.
- Real end to end (`test_real_browser_against_a_real_sandbox`): a small Flask shop is built and started in the sandbox, then crawled by the real browser container. The 500 page is flagged high, the page with a JavaScript error is flagged `UI-JS` with the error text, the logout link is not opened, the form is not submitted, external links are not followed, screenshots are real PNGs, and the saved report shows the app's public URL.

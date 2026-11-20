"""AgnoGuard's UI crawler. Runs INSIDE the pinned Playwright container, never on the host.

It is copied into the container with `docker cp` and started as `python ui_crawler.py config.json`.
It only uses the Python standard library and Playwright (both in the image).

What it does, read-only:
- Opens the start page, then follows links on the same origin (breadth first) within the
  page, depth and time limits from the config.
- For every page: HTTP status, load time, title, uncaught JavaScript errors, console errors,
  failed requests, number of links and forms, and a screenshot.
- Never submits forms, never clicks buttons, dismisses dialogs (confirm/alert/prompt), blocks
  downloads and pop-up windows, and skips links that look like they change state
  (logout, delete, remove, …).
- Test-login headers are added only to requests for the app's own origin, so they never
  reach third-party sites.

Writes out/results.json and out/shot-NN.png.
"""

import json
import re
import sys
import time
from collections import deque
from pathlib import Path
from urllib.parse import urldefrag, urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

STATEFUL = re.compile(r"(log-?out|sign-?out|logoff|delete|remove|destroy|unsubscribe|deactivate|reset|drop|purge|cancel)", re.I)
FILES = re.compile(r"\.(pdf|zip|rar|7z|gz|tar|exe|msi|dmg|apk|iso|mp3|mp4|avi|mov|wav|png|jpe?g|gif|webp|svg|ico|csv|xlsx?|docx?|pptx?)$", re.I)
MAX_MESSAGES = 20
MAX_TEXT = 500
PER_PATH = 3  # at most this many URLs that differ only in their query string


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def main(config_path: str) -> None:
    cfg = json.loads(Path(config_path).read_text(encoding="utf-8"))
    out = Path(cfg["outDir"])
    out.mkdir(parents=True, exist_ok=True)
    base = cfg["baseUrl"].rstrip("/")
    origin = urlparse(base)
    max_pages, max_depth = int(cfg["maxPages"]), int(cfg["maxDepth"])
    deadline = time.monotonic() + float(cfg["maxSeconds"])
    page_timeout_ms = int(float(cfg["pageTimeoutSeconds"]) * 1000)
    headers = {str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}

    def same_origin(url: str) -> bool:
        u = urlparse(url)
        return (u.scheme, u.hostname, u.port) == (origin.scheme, origin.hostname, origin.port)

    def key_of(url: str) -> tuple[str, str]:
        u = urlparse(url)
        return (u.path or "/", u.query)

    pages: list[dict] = []
    skipped = {"external": 0, "stateful": [], "files": 0, "overLimit": 0}
    seen: set[tuple[str, str]] = set()
    per_path: dict[str, int] = {}
    queue: deque[tuple[str, int, str | None]] = deque([(base + cfg.get("startPath", "/"), 0, None)])
    stopped_by = "done"

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            accept_downloads=False,
            service_workers="block",
            user_agent=None,
        )
        context.set_default_navigation_timeout(page_timeout_ms)
        context.set_default_timeout(page_timeout_ms)
        if headers:

            def add_headers(route, request):
                if same_origin(request.url):
                    route.continue_(headers={**request.headers, **headers})
                else:
                    route.continue_()

            context.route("**/*", add_headers)
        context.on("page", lambda pg: pg.close() if len(context.pages) > 1 else None)  # pop-ups

        while queue:
            if len(pages) >= max_pages:
                stopped_by = "maxPages"
                skipped["overLimit"] = len(queue)
                break
            if time.monotonic() > deadline:
                stopped_by = "time"
                skipped["overLimit"] = len(queue)
                break
            url, depth, parent = queue.popleft()
            k = key_of(url)
            if k in seen:
                continue
            seen.add(k)

            page = context.new_page()
            console_errors: list[str] = []
            page_errors: list[str] = []
            failed: list[dict] = []
            page.on("dialog", lambda d: d.dismiss())
            page.on("console", lambda m: m.type == "error" and len(console_errors) < MAX_MESSAGES and console_errors.append(_short(m.text)))
            page.on("pageerror", lambda e: len(page_errors) < MAX_MESSAGES and page_errors.append(_short(e)))

            def on_response(resp, page_url=url):
                if resp.status >= 400 and resp.url != page_url and len(failed) < MAX_MESSAGES:
                    failed.append({"url": _short(resp.url), "status": resp.status, "sameOrigin": same_origin(resp.url)})

            def on_failed(req):
                if len(failed) < MAX_MESSAGES:
                    failed.append({"url": _short(req.url), "error": _short(req.failure or "failed"), "sameOrigin": same_origin(req.url)})

            page.on("response", on_response)
            page.on("requestfailed", on_failed)

            record = {"url": url, "path": urlparse(url).path or "/", "depth": depth, "linkedFrom": parent}
            start = time.monotonic()
            try:
                resp = page.goto(url, wait_until="load")
                record["loadMs"] = round((time.monotonic() - start) * 1000)
                record["status"] = resp.status if resp else None
                try:
                    page.wait_for_load_state("networkidle", timeout=3000)
                except PlaywrightError:
                    pass  # pages that keep polling never go idle; that's fine
                record["finalUrl"] = page.url
                record["title"] = _short(page.title())
                info = page.evaluate(
                    "() => ({links: [...document.querySelectorAll('a[href]')].map(a => a.href),"
                    " forms: document.forms.length})"
                )
                record["forms"] = int(info.get("forms") or 0)
                shot = out / f"shot-{len(pages) + 1:02d}.png"
                page.screenshot(path=str(shot), full_page=False)
                record["screenshot"] = shot.name
                links = [urldefrag(h)[0] for h in info.get("links") or [] if isinstance(h, str)]
                record["links"] = len(links)
                if same_origin(page.url) and depth < max_depth:
                    for link in links:
                        if not link.startswith(("http://", "https://")):
                            continue
                        if not same_origin(link):
                            skipped["external"] += 1
                            continue
                        path = urlparse(link).path
                        if FILES.search(path):
                            skipped["files"] += 1
                            continue
                        if STATEFUL.search(link):
                            if len(skipped["stateful"]) < MAX_MESSAGES and path not in skipped["stateful"]:
                                skipped["stateful"].append(path)
                            continue
                        lk = key_of(link)
                        if lk in seen:
                            continue
                        if per_path.get(lk[0], 0) >= PER_PATH:
                            continue
                        per_path[lk[0]] = per_path.get(lk[0], 0) + 1
                        queue.append((link, depth + 1, record["path"]))
            except PlaywrightError as exc:
                record["loadMs"] = round((time.monotonic() - start) * 1000)
                record["error"] = _short(str(exc).splitlines()[0] if str(exc) else "Navigation failed")
            record["consoleErrors"] = console_errors
            record["pageErrors"] = page_errors
            record["failedRequests"] = failed
            pages.append(record)
            try:
                page.close()
            except PlaywrightError:
                pass

        version = browser.version
        browser.close()

    result = {"pages": pages, "skipped": skipped, "stoppedBy": stopped_by, "browser": f"Chromium {version}"}
    (out / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1])

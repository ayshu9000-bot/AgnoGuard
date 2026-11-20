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
- Network guard: requests that can change data (POST, PUT, PATCH, DELETE, …) are stopped in
  the browser unless the run was approved to submit forms; even then only to the app itself.

Writes out/results.json and out/shot-NN.png.

Journeys (config "journeys": true): after the crawl it prints a ready line and then executes
one step at a time read from stdin (open, click, fill, select, back, quit), answering each with
the page state. Lines it writes for AgnoGuard start with "@@AG ". It never decides anything:
AgnoGuard's backend chooses (and checks) every step. Journey screenshots: out/jNN-SS.png.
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
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SHOT_NAME = re.compile(r"^j\d{2}-\d{2}\.png$")
MAX_ELEMENTS = 80
MAX_FILL = 200
PREFIX = "@@AG "

# Marks the visible, usable elements of the page with data-ag-id and describes them.
ELEMENTS_JS = """(max) => {
  const sel = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=link], [onclick]';
  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    const st = getComputedStyle(el);
    if (r.width === 0 || r.height === 0 || st.visibility === 'hidden' || st.display === 'none') continue;
    n += 1;
    el.setAttribute('data-ag-id', String(n));
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const form = el.closest('form');
    const label = (el.labels && el.labels[0] && el.labels[0].innerText) || '';
    const text = (el.innerText || el.value || el.getAttribute('aria-label') || el.getAttribute('title') || el.getAttribute('placeholder') || label || el.getAttribute('name') || '').trim();
    const submits = !!form && ((tag === 'button' && (type === '' || type === 'submit')) || (tag === 'input' && (type === 'submit' || type === 'image')));
    out.push({id: n, tag, type, text: text.slice(0, 80), label: label.trim().slice(0, 60),
              href: tag === 'a' ? el.href : null, name: el.getAttribute('name'), inForm: !!form, submits,
              disabled: !!el.disabled, value: (tag === 'input' || tag === 'textarea') && type !== 'password' ? String(el.value || '').slice(0, 60) : null});
    if (out.length >= max) break;
  }
  return out;
}"""


def _short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 1] + "…"


def emit(message: dict) -> None:
    sys.stdout.write(PREFIX + json.dumps(message) + "\n")
    sys.stdout.flush()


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
        allow_submit = bool(cfg.get("allowFormSubmit"))
        guard = {"blocked": [], "blockedUrls": set(), "stayOnSite": False}

        def route_all(route, request):
            """The network guard. Plain code, so no page and no AI reply can talk its way past it."""
            own = same_origin(request.url)
            unsafe = request.method.upper() not in SAFE_METHODS
            try:
                leaving = guard["stayOnSite"] and not own and request.is_navigation_request() and request.frame.parent_frame is None
            except PlaywrightError:
                leaving = False
            if (unsafe and not (allow_submit and own)) or leaving:
                if len(guard["blocked"]) < MAX_MESSAGES:
                    guard["blocked"].append({"method": request.method, "url": _short(request.url), "why": "left the site" if leaving else "changes data"})
                guard["blockedUrls"].add(request.url)
                route.abort("blockedbyclient")
            elif own and headers:
                route.continue_(headers={**request.headers, **headers})
            else:
                route.continue_()

        context.route("**/*", route_all)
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
                if req.url in guard["blockedUrls"]:
                    return  # stopped by our own guard: reported as blocked, not as an app failure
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
        result = {"pages": pages, "skipped": skipped, "stoppedBy": stopped_by, "browser": f"Chromium {version}", "blocked": list(guard["blocked"])}
        (out / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

        if cfg.get("journeys"):
            guard["stayOnSite"] = True
            guard["blocked"].clear()
            emit({"type": "ready", "pages": [{"path": p["path"], "title": p.get("title"), "status": p.get("status")} for p in pages[:40]]})
            Journeys(context, base, same_origin, guard, out, page_timeout_ms).serve()
        browser.close()


class Journeys:
    """Executes one step at a time from stdin. Every step is checked here too: same site only,
    no data-changing links, only real fields are filled, and the network guard still applies."""

    def __init__(self, context, base, same_origin, guard, out, timeout_ms):
        self.context, self.base, self.same_origin, self.guard, self.out = context, base, same_origin, guard, out
        self.timeout_ms = timeout_ms
        self.page = None
        self.events = {"consoleErrors": [], "pageErrors": [], "failedRequests": [], "responses": []}

    def serve(self) -> None:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
            except ValueError:
                emit({"type": "error", "error": "bad command"})
                continue
            if cmd.get("cmd") == "quit":
                break
            try:
                emit(self.handle(cmd))
            except PlaywrightError as exc:
                emit({"type": "state", **self.state(cmd.get("shot")), "actionError": _short(str(exc).splitlines()[0] if str(exc) else "failed")})
            except Exception as exc:  # noqa: BLE001 - always answer, never hang the host
                emit({"type": "error", "error": _short(f"{type(exc).__name__}: {exc}")})

    def _new_page(self):
        if self.page is not None:
            try:
                self.page.close()
            except PlaywrightError:
                pass
        page = self.context.new_page()
        ev = self.events
        page.on("dialog", lambda d: d.dismiss())
        page.on("console", lambda m: m.type == "error" and len(ev["consoleErrors"]) < MAX_MESSAGES and ev["consoleErrors"].append(_short(m.text)))
        page.on("pageerror", lambda e: len(ev["pageErrors"]) < MAX_MESSAGES and ev["pageErrors"].append(_short(e)))

        def main_nav(req) -> bool:
            try:
                return req.is_navigation_request() and req.frame.parent_frame is None
            except PlaywrightError:
                return False

        def on_response(resp):
            if main_nav(resp.request):
                ev["responses"].append({"url": _short(resp.url), "status": resp.status})
            elif resp.status >= 400 and len(ev["failedRequests"]) < MAX_MESSAGES:
                ev["failedRequests"].append({"url": _short(resp.url), "status": resp.status, "method": resp.request.method, "sameOrigin": self.same_origin(resp.url)})

        def on_failed(req):
            if req.url not in self.guard["blockedUrls"] and len(ev["failedRequests"]) < MAX_MESSAGES:
                ev["failedRequests"].append({"url": _short(req.url), "error": _short(req.failure or "failed"), "method": req.method, "sameOrigin": self.same_origin(req.url)})

        page.on("response", on_response)
        page.on("requestfailed", on_failed)
        self.page = page
        return page

    def _settle(self) -> None:
        try:
            self.page.wait_for_load_state("load", timeout=self.timeout_ms)
            self.page.wait_for_load_state("networkidle", timeout=3000)
        except PlaywrightError:
            pass

    def _element(self, element_id):
        return self.page.locator(f'[data-ag-id="{int(element_id)}"]').first

    def handle(self, cmd: dict) -> dict:
        kind = cmd.get("cmd")
        if kind == "open":
            path = str(cmd.get("path") or "/")
            if not path.startswith("/") or path.startswith("//"):
                return {"type": "refused", "error": "path must be on the site"}
            page = self._new_page()
            page.goto(self.base + path, wait_until="load")
            self._settle()
        elif kind in ("click", "fill", "select"):
            if self.page is None:
                return {"type": "refused", "error": "no page open"}
            el = self._element(cmd.get("id"))
            if el.count() == 0:
                return {"type": "refused", "error": "no such element"}
            info = el.evaluate("e => ({tag: e.tagName.toLowerCase(), type: (e.getAttribute('type')||'').toLowerCase(), href: e.href || '', text: (e.innerText||e.value||'').slice(0,80)})")
            if kind == "click":
                if STATEFUL.search(info["href"] or "") or STATEFUL.search(info["text"] or ""):
                    return {"type": "refused", "error": "looks like it changes data (log out, delete, …)"}
                if info["href"] and info["href"].startswith(("http://", "https://")) and not self.same_origin(info["href"]):
                    return {"type": "refused", "error": "goes to another site"}
                el.click(timeout=self.timeout_ms)
                self._settle()
            elif kind == "fill":
                if info["tag"] not in ("input", "textarea") or info["type"] in ("file", "checkbox", "radio", "submit", "button", "image", "reset"):
                    return {"type": "refused", "error": "not a text field"}
                el.fill(str(cmd.get("text") or "")[:MAX_FILL], timeout=self.timeout_ms)
            else:
                if info["tag"] != "select":
                    return {"type": "refused", "error": "not a list"}
                value = str(cmd.get("value") or "")[:MAX_FILL]
                try:
                    el.select_option(label=value, timeout=5000)
                except PlaywrightError:
                    el.select_option(value=value, timeout=5000)
                self._settle()
        elif kind == "back":
            if self.page is None:
                return {"type": "refused", "error": "no page open"}
            self.page.go_back(wait_until="load")
            self._settle()
        else:
            return {"type": "refused", "error": "unknown step"}
        return {"type": "state", **self.state(cmd.get("shot"))}

    def state(self, shot) -> dict:
        ev = self.events
        report = {k: list(v) for k, v in ev.items()}
        report["blocked"] = list(self.guard["blocked"])
        for v in ev.values():
            v.clear()
        self.guard["blocked"].clear()
        if self.page is None:
            return report
        page = self.page
        report["url"] = page.url
        report["path"] = urlparse(page.url).path or "/"
        report["onSite"] = self.same_origin(page.url)
        try:
            report["title"] = _short(page.title())
            report["elements"] = page.evaluate(ELEMENTS_JS, MAX_ELEMENTS)
            report["text"] = " ".join((page.inner_text("body", timeout=5000) or "").split())[:2000]
        except PlaywrightError:
            report.setdefault("elements", [])
            report.setdefault("text", "")
        if isinstance(shot, str) and SHOT_NAME.match(shot):
            try:
                page.screenshot(path=str(self.out / shot), full_page=False)
                report["screenshot"] = shot
            except PlaywrightError:
                pass
        return report


if __name__ == "__main__":
    main(sys.argv[1])

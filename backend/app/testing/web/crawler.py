"""AgnoGuard's UI crawler. Runs INSIDE the pinned Playwright container, never on the host.

It is copied into the container with `docker cp` and started there as `python ui_crawler.py config.json`.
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
- Test login (config "login"): before the crawl it opens the login page, fills the username and
  password, and submits that one form. Only during that step may a data-changing request go out,
  and only to the app itself. The credentials are never written to results.json.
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
import shutil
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
USERNAME_GUESS = (
    'input[autocomplete="username"]', 'input[type="email"]', 'input[name*="email" i]', 'input[name*="user" i]',
    'input[id*="email" i]', 'input[id*="user" i]', 'input[name*="login" i]',
    'input[type="tel"]', 'input[name*="phone" i]', 'input[name*="mobile" i]', 'input[id*="phone" i]', 'input[id*="mobile" i]',
    'input[type="text"]',
)
SUBMIT_GUESS = ('button[type="submit"]', 'input[type="submit"]', 'form button:not([type])')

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


# Which of the rules' selectors match something visible on the page (plain data in, booleans out).
WALL_JS = """(sels) => {
  const visible = (el) => { const r = el.getBoundingClientRect(); const st = getComputedStyle(el); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const out = {};
  for (const [kind, list] of Object.entries(sels)) {
    out[kind] = list.some((s) => { try { return [...document.querySelectorAll(s)].some(visible); } catch (e) { return false; } });
  }
  out._textInput = [...document.querySelectorAll('input:not([type=hidden]):not([type=password]):not([type=checkbox]):not([type=radio]):not([type=submit])')].some(visible);
  out._links = [...document.querySelectorAll('a[href]')].filter((a) => visible(a) && !/^#?$/.test(a.getAttribute('href') || '')).length;
  return out;
}"""


def _matches(patterns, text: str) -> bool:
    return any(re.search(p, text, re.I) for p in patterns)


def classify_wall(found: dict, status, requested: str, final: str, text: str, rules: dict, kinds=None):
    """Is this page something the crawler cannot pass without the owner? Plain rules, no AI.
    Returns {kind, reason} or None. A page that is simply the login page (opened on purpose) is not a wall;
    being sent there from another page, an HTTP 401/403, a password field on any other page, a
    one-time-code field or a CAPTCHA is."""
    walls = rules.get("walls") or {}
    for kind in rules.get("order") or []:
        w = walls.get(kind) or {}
        if kinds and kind not in kinds:
            continue
        if kind == "login":
            if status in (w.get("statuses") or []):
                if _matches(w.get("notWallText") or [], text):
                    continue  # e.g. a dev server refusing this host name: a setup problem, not a sign-in
                return {"kind": "login", "reason": f"The app answered {status}: signing in is required."}
            if found.get("login"):
                if _matches(w.get("notWallPaths") or [], final):
                    continue
                if requested != final:
                    return {"kind": "login", "reason": f"{requested} sends you to a sign-in page ({final}).", "loginPath": final}
                if _matches(w.get("loginPaths") or [], final):
                    continue  # the login page itself
                return {"kind": "login", "reason": f"{final} asks for a password."}
            # A sign-in screen without a password field (email or phone code): a sign-in prompt, a field for it,
            # and a sparse page. A home page with a newsletter box and many links is not one.
            if found.get("signin") and _matches(w.get("signInText") or [], text) and int(found.get("_links") or 0) <= int(w.get("maxLinks", 5)):
                if _matches(w.get("notWallPaths") or [], final) or (requested == final and _matches(w.get("loginPaths") or [], final)):
                    continue
                if found.get("phone-login") and "phone-login" in walls:
                    return {"kind": "phone-login", "reason": f"{final} asks for a mobile number.", **({"loginPath": final} if requested != final else {})}
                return {"kind": "login", "reason": f"{final} is a sign-in screen (email or phone).", **({"loginPath": final} if requested != final else {})}
        elif kind == "social-login":
            login_w = walls.get("login") or {}
            if int(found.get("_links") or 0) <= int(w.get("maxLinks", 5)) and _matches(w.get("textPatterns") or [], text):
                if _matches(login_w.get("notWallPaths") or [], final) or (requested == final and _matches(login_w.get("loginPaths") or [], final)):
                    continue
                return {"kind": "social-login", "reason": f"{final} only offers sign-in through another company (Google, Apple, …)."}
        elif found.get(kind):
            return {"kind": kind, "reason": f"{final} shows a {w.get('label', kind).lower()} step."}
        elif kind == "otp" and found.get("_textInput") and _matches(w.get("textPatterns") or [], text):
            return {"kind": "otp", "reason": f"{final} asks for a verification code."}
    return None


def look_for_wall(page, status, requested: str, rules: dict, kinds=None):
    if not rules:
        return None
    sels = {k: (v.get("selectors") or []) for k, v in (rules.get("walls") or {}).items()}
    sels["signin"] = (rules.get("walls") or {}).get("login", {}).get("signInSelectors") or []
    try:
        found = page.evaluate(WALL_JS, sels)
        text = " ".join((page.inner_text("body", timeout=3000) or "").split())[:3000]
    except PlaywrightError:
        return None
    wall = classify_wall(found, status, requested, urlparse(page.url).path or "/", text, rules, kinds)
    if wall:
        try:
            wall["uiContext"] = page.evaluate(
                """() => {
                  const visible = (el) => { const r = el.getBoundingClientRect(); const st = getComputedStyle(el); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
                  const inputs = [];
                  for (const el of document.querySelectorAll('input:not([type=hidden]):not([type=submit]):not([type=button]), select, textarea')) {
                    if (!visible(el)) continue;
                    const id = el.id || '';
                    let lbl = '';
                    if (id) {
                      const l = document.querySelector('label[for="' + id.replace(/"/g, '') + '"]');
                      if (l) lbl = (l.innerText || '').trim();
                    }
                    if (!lbl && el.closest('label')) lbl = (el.closest('label').innerText || '').trim();
                    inputs.push({
                      tag: el.tagName.toLowerCase(),
                      type: (el.getAttribute('type') || 'text').toLowerCase(),
                      name: (el.getAttribute('name') || '').slice(0, 60),
                      id: id.slice(0, 60),
                      placeholder: (el.getAttribute('placeholder') || '').slice(0, 80),
                      autocomplete: (el.getAttribute('autocomplete') || '').slice(0, 40),
                      ariaLabel: (el.getAttribute('aria-label') || '').slice(0, 80),
                      labelText: lbl.slice(0, 80),
                    });
                    if (inputs.length >= 10) break;
                  }
                  const headings = [...document.querySelectorAll('h1,h2,h3')].filter(visible).map((h) => (h.innerText || '').trim().slice(0, 80)).filter(Boolean).slice(0, 4);
                  const buttons = [...document.querySelectorAll('button,[type=submit]')].filter(visible).map((b) => (b.innerText || b.value || '').trim().slice(0, 40)).filter(Boolean).slice(0, 5);
                  return {inputs, headings, buttons};
                }"""
            )
            wall["uiContext"]["pageText"] = text[:600]
        except PlaywrightError:
            pass
    return wall


# Things a person could click, as the explorer sees them: links and buttons, plus what looks clickable
# (cursor: pointer), because single-page apps often use plain divs. Marks them data-ag-x.
EXPLORE_JS = """(max) => {
  const visible = (el) => { const r = el.getBoundingClientRect(); const st = getComputedStyle(el); return r.width > 0 && r.height > 0 && st.visibility !== 'hidden' && st.display !== 'none'; };
  const named = (el) => (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || el.value || '').trim().replace(/\\s+/g, ' ');
  const out = []; const seen = new Set();
  const add = (el) => {
    if (out.length >= max || seen.has(el) || !visible(el)) return;
    const tag = el.tagName.toLowerCase();
    if (['input', 'textarea', 'select', 'html', 'body'].includes(tag)) return;
    const form = el.closest('form'); const type = (el.getAttribute('type') || '').toLowerCase();
    seen.add(el); el.setAttribute('data-ag-x', String(out.length + 1));
    out.push({id: out.length + 1, tag, role: el.getAttribute('role'), type, text: named(el).slice(0, 80), href: tag === 'a' ? el.href : null, name: el.getAttribute('name') || el.id || null,
              inForm: !!form, submits: !!form && tag === 'button' && (type === '' || type === 'submit'), disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true'});
  };
  for (const el of document.querySelectorAll('a[href], button, [role=button], [role=link], [role=tab], [role=menuitem], [onclick], summary')) add(el);
  for (const el of document.querySelectorAll('div, span, li, img, svg')) {
    if (out.length >= max) break;
    if (getComputedStyle(el).cursor !== 'pointer' || seen.has(el)) continue;
    if (el.querySelector('a[href], button') || [...seen].some((s) => s.contains(el))) continue;
    const label = named(el);
    if (label.length > 0 && label.length <= 60) add(el);
  }
  return out;
}"""


def screen_signature(path: str, text: str, interactive: int) -> tuple:
    """Two screens are the same when they have the same address, the same words and the same number of controls."""
    return (path, hash(" ".join(text.split())[:1200]), interactive)


def pick_candidates(elements: list, rules: dict, here: str, same_origin) -> tuple[list, list]:
    """What the explorer may click on this screen, and what it leaves alone (and why). Plain rules, no AI:
    never something that could change data, send something or log out; never a form submit; never another
    site; never an ordinary link to another page (the page crawl opens those)."""
    avoid = [re.compile(p, re.I) for p in rules.get("avoid") or []]
    limit = int(rules.get("maxLabel", 40))
    keep, left_alone, seen = [], [], set()
    for e in elements:
        text = " ".join(str(e.get("text") or "").split())
        if e.get("disabled") or not text or len(text) > limit * 2:
            continue
        key = (e.get("tag"), text)
        if key in seen:
            continue
        seen.add(key)
        href = e.get("href") or ""
        if e.get("tag") == "a" and href:
            if not same_origin(href):
                left_alone.append({"text": text[:limit], "why": "goes to another site"})
                continue
            if urldefrag(href)[0] != urldefrag(here)[0]:
                continue
        if e.get("submits"):
            left_alone.append({"text": text[:limit], "why": "sends a form"})
            continue
        if any(r.search(f"{text} {href} {e.get('name') or ''}") for r in avoid):
            left_alone.append({"text": text[:limit], "why": "could change data, send something or log out"})
            continue
        keep.append({**e, "text": text})
    return keep, left_alone


class Explorer:
    """Opens the screens of a single-page app that has no ordinary links: clicks one safe control at a time, notices
    when the screen changed, records it like a page, and starts over from the page it came from. The network guard
    still stops every data-changing request, and the browser cannot leave the site."""

    def __init__(self, context, same_origin, out, rules, clicks, deadline, max_pages, pages, timeout_ms):
        self.context, self.same_origin, self.out, self.rules = context, same_origin, out, rules
        self.clicks_left, self.deadline, self.max_pages, self.pages, self.timeout_ms = clicks, deadline, max_pages, pages, timeout_ms
        self.facts = {"clicked": 0, "candidates": 0, "newScreens": 0, "left": 0, "leftAlone": []}
        self.seen_sigs: set = set()
        self.events: dict = {}

    def _out_of_budget(self) -> bool:
        return self.clicks_left <= 0 or time.monotonic() > self.deadline or len(self.pages) >= self.max_pages

    def _settle(self, page) -> None:
        try:
            page.wait_for_load_state("networkidle", timeout=3000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(int(self.rules.get("settleMs", 700)))

    def _click(self, page, tag: str, text: str) -> bool:
        match = [e for e in page.evaluate(EXPLORE_JS, 60) if e["tag"] == tag and " ".join(str(e["text"]).split()) == text]
        if not match:
            return False
        page.locator(f'[data-ag-x="{match[0]["id"]}"]').first.click(timeout=self.timeout_ms)
        self._settle(page)
        return True

    def _open(self, start_url: str, steps: list):
        """A fresh page at `start_url`, then the clicks that lead to the screen being explored."""
        page = self.context.new_page()
        ev = self.events = {"consoleErrors": [], "pageErrors": [], "failedRequests": []}
        page.on("dialog", lambda d: d.dismiss())
        page.on("console", lambda m: m.type == "error" and len(ev["consoleErrors"]) < MAX_MESSAGES and ev["consoleErrors"].append(_short(m.text)))
        page.on("pageerror", lambda e: len(ev["pageErrors"]) < MAX_MESSAGES and ev["pageErrors"].append(_short(e)))
        page.on("response", lambda r: r.status >= 400 and len(ev["failedRequests"]) < MAX_MESSAGES and ev["failedRequests"].append({"url": _short(r.url), "status": r.status, "sameOrigin": self.same_origin(r.url)}))
        page.goto(start_url, wait_until="load")
        self._settle(page)
        for tag, text in steps:
            if not self._click(page, tag, text):
                break
        return page

    def _look(self, page) -> tuple[str, str, list]:
        els = page.evaluate(EXPLORE_JS, 60)
        u = urlparse(page.url)
        path = (u.path or "/") + (f"?{u.query}" if u.query else "") + (f"#{u.fragment}" if u.fragment else "")
        return path, page.inner_text("body", timeout=3000) or "", els

    def explore(self, starts: list) -> dict:
        queue = deque((r["url"], r["path"], [], 1) for r in starts)
        while queue and not self._out_of_budget():
            url, label, steps, depth = queue.popleft()
            try:
                queue.extend(self._explore_screen(url, label, steps, depth))
            except PlaywrightError:
                continue
        return self.facts

    def _explore_screen(self, start_url: str, label: str, steps: list, depth: int) -> list:
        """Click each safe control of one screen. Returns the new screens found (to explore one level deeper)."""
        page = self._open(start_url, steps)
        try:
            path, text, els = self._look(page)
            self.seen_sigs.add(screen_signature(path, text, len(els)))
            keep, left_alone = pick_candidates(els, self.rules, page.url, self.same_origin)
        finally:
            page.close()
        known = {(x["text"], x["why"]) for x in self.facts["leftAlone"]}
        for x in left_alone:
            if (x["text"], x["why"]) not in known and len(self.facts["leftAlone"]) < 20:
                self.facts["leftAlone"].append(x)
        keep = keep[: int(self.rules.get("maxPerScreen", 12))]
        self.facts["candidates"] += len(keep)
        found: list = []
        for i, cand in enumerate(keep):
            if self._out_of_budget():
                self.facts["left"] += len(keep) - i
                break
            self.clicks_left -= 1
            self.facts["clicked"] += 1
            started = time.monotonic()
            try:
                page = self._open(start_url, steps)
            except PlaywrightError:
                continue
            try:
                if not self._click(page, cand["tag"], cand["text"]) or not self.same_origin(page.url):
                    continue
                load_ms = round((time.monotonic() - started) * 1000)
                new_path, new_text, new_els = self._look(page)
                sig = screen_signature(new_path, new_text, len(new_els))
                if sig in self.seen_sigs:
                    continue  # nothing new on screen: a toggle, a tooltip, a screen already seen
                self.seen_sigs.add(sig)
                shot = self.out / f"shot-{len(self.pages) + 1:02d}.png"
                page.screenshot(path=str(shot), full_page=False)
                info = page.evaluate("() => ({links: document.querySelectorAll('a[href]').length, forms: document.forms.length, password: !!document.querySelector('input[type=password]')})")
                shown = new_path if new_path != path else f"{label} › {cand['text'][:30]}"
                self.pages.append({
                    "url": page.url, "path": shown, "depth": depth, "linkedFrom": label, "via": "click", "trigger": cand["text"],
                    "status": None, "loadMs": load_ms, "title": _short(page.title()), "links": int(info.get("links") or 0), "forms": int(info.get("forms") or 0),
                    "asksLogin": bool(info.get("password")), "interactive": len(new_els), "inputs": sum(1 for e in new_els if e["tag"] in ("input", "textarea", "select")),
                    "offers": list(dict.fromkeys(e["text"] for e in new_els if e["text"]))[:12],
                    "consoleErrors": list(self.events["consoleErrors"]), "pageErrors": list(self.events["pageErrors"]), "failedRequests": list(self.events["failedRequests"]),
                    "screenshot": shot.name,
                })  # fmt: skip
                self.facts["newScreens"] += 1
                if depth < int(self.rules.get("maxDepth", 2)):
                    found.append((start_url, shown, steps + [(cand["tag"], cand["text"])], depth + 1))
            except PlaywrightError:
                continue
            finally:
                try:
                    page.close()
                except PlaywrightError:
                    pass
        return found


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
    if cfg.get("resumeFrom"):  # the saved state of a run that stopped for the owner (copied in as read-only files)
        shutil.copytree(cfg["resumeFrom"], out, dirs_exist_ok=True, copy_function=shutil.copyfile)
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

    rules = cfg.get("rules") or {}
    # Stop and wait for the owner at a sign-in, code or CAPTCHA we have no answer for (and save where we were).
    pause_on = bool(cfg.get("pauseOnInput")) and bool(rules) and not cfg.get("skipWalls")
    pages: list[dict] = []
    skipped = {"external": 0, "stateful": [], "files": 0, "overLimit": 0}
    seen: set[tuple[str, str]] = set()
    per_path: dict[str, int] = {}
    queue: deque[tuple[str, int, str | None]] = deque([(base + cfg.get("startPath", "/"), 0, None)])
    stopped_by = "done"
    saved: dict = {}
    if cfg.get("resume") and (out / "pause.json").is_file():  # continue where the earlier run stopped
        saved = json.loads((out / "pause.json").read_text(encoding="utf-8"))
        pages, skipped = saved["pages"], saved["skipped"]
        seen = {(k[0], k[1]) for k in saved["seen"]}
        per_path = saved["perPath"]
        queue = deque((q[0], q[1], q[2]) for q in saved["queue"])
    need: dict | None = None

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
        storage = out / "storage.json"
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            accept_downloads=False,
            service_workers="block",
            user_agent=None,
            storage_state=str(storage) if cfg.get("resume") and storage.is_file() else None,
        )
        context.set_default_navigation_timeout(page_timeout_ms)
        context.set_default_timeout(page_timeout_ms)
        allow_submit = bool(cfg.get("allowFormSubmit"))
        guard = {"blocked": [], "blockedUrls": set(), "stayOnSite": False, "loggingIn": False}

        def route_all(route, request):
            """The network guard. Plain code, so no page and no AI reply can talk its way past it."""
            own = same_origin(request.url)
            unsafe = request.method.upper() not in SAFE_METHODS
            try:
                leaving = guard["stayOnSite"] and not own and request.is_navigation_request() and request.frame.parent_frame is None
            except PlaywrightError:
                leaving = False
            if (unsafe and not ((allow_submit or guard["loggingIn"]) and own)) or leaving:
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

        login_result = saved.get("login")
        asked = (saved.get("need") or {}).get("kind")
        code = (cfg.get("input") or {}).get("code")
        if cfg.get("resume") and asked == "otp" and code:
            # The one-time code the owner typed goes into the page that asked for it (the cookies were restored).
            guard["loggingIn"] = True
            try:
                login_result = provide_code(context, base, (saved["need"].get("path") or "/"), code, rules, out)
                login_result["loginPath"] = (saved.get("login") or {}).get("loginPath") or login_result["loginPath"]
            finally:
                guard["loggingIn"] = False
        elif cfg.get("login") and not (cfg.get("resume") and (login_result or {}).get("ok") and asked not in ("login", "phone-login")):
            guard["loggingIn"] = True
            try:
                login = dict(cfg["login"])
                if not login.get("login_path") and saved.get("need", {}).get("loginPath"):
                    login["login_path"] = saved["need"]["loginPath"]  # the page the app sent us to
                login_result = sign_in(context, base, login, cfg.get("startPath", "/"), out, rules if pause_on else None)
            finally:
                guard["loggingIn"] = False
        if login_result and login_result.get("ok") and login_result.get("finalPath") and (not saved or asked in ("login", "phone-login", "otp")):
            # Start where a signed-in user lands: that is where the app behind the login begins.
            queue.appendleft((base + login_result["finalPath"], 0, None))
        if pause_on and login_result and not login_result.get("ok"):
            need = login_result.get("need") or {"kind": "login", "reason": login_result.get("reason") or "Signing in did not work.", "path": login_result.get("loginPath") or "/", "stage": "sign-in", "screenshot": "shot-login.png" if login_result.get("screenshot") else None}

        while queue and need is None:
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
                    " forms: document.forms.length, password: !!document.querySelector('input[type=password]')})"
                )
                record["forms"] = int(info.get("forms") or 0)
                record["asksLogin"] = bool(info.get("password"))
                try:  # what the screen offers (never typed values): counted, so a one-screen app is not mistaken for a finished one
                    els = page.evaluate(ELEMENTS_JS, MAX_ELEMENTS)
                    record["interactive"] = len(els)
                    record["inputs"] = sum(1 for e in els if e["tag"] in ("input", "textarea", "select"))
                    record["offers"] = list(dict.fromkeys(e["text"] for e in els if e["text"] and e["tag"] in ("button", "a") or e["text"] and e.get("type") in ("submit", "button")))[:12]
                except PlaywrightError:
                    record["interactive"] = 0
                wall = look_for_wall(page, record["status"], urlparse(url).path or "/", rules) if pause_on else None
                shot = out / ("shot-wall.png" if wall else f"shot-{len(pages) + 1:02d}.png")
                page.screenshot(path=str(shot), full_page=False)
                record["screenshot"] = shot.name
                if wall:  # nothing more can be done here without the owner: keep this page for after they answer
                    need = {**wall, "path": urlparse(url).path or "/", "stage": "crawl", "screenshot": shot.name}
                    queue.appendleft((url, depth, parent))
                    seen.discard(k)
                    page.close()
                    break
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

        explore_facts = None
        if cfg.get("explore") and need is None and pages and time.monotonic() < deadline + 5:
            guard["stayOnSite"] = True  # the explorer cannot leave the site; data-changing requests are still stopped
            try:
                starts = [p for p in pages if not p.get("error") and not p.get("via") and isinstance(p.get("status"), int) and p["status"] < 400 and same_origin(p["url"]) and not p.get("asksLogin")]
                explore_deadline = time.monotonic() + max(30.0, float(cfg["maxSeconds"]) * 0.5)
                explore_facts = Explorer(context, same_origin, out, cfg.get("exploreRules") or {}, int(cfg.get("exploreClicks") or 0), explore_deadline, max_pages, pages, page_timeout_ms).explore(starts)
            finally:
                guard["stayOnSite"] = False
        version = browser.version
        result = {"pages": pages, "skipped": skipped, "stoppedBy": stopped_by, "browser": f"Chromium {version}", "blocked": list(guard["blocked"]), "login": login_result, "explore": explore_facts, "explored": explore_facts is not None}
        if need:
            need = {**need, "pagesDone": len(pages), "pagesWaiting": len(queue)}
            result["paused"] = need
            state = {"need": need, "pages": pages, "skipped": skipped, "seen": [list(x) for x in seen], "perPath": per_path, "queue": [list(q) for q in queue], "login": login_result}
            (out / "pause.json").write_text(json.dumps(state), encoding="utf-8")
            context.storage_state(path=str(out / "storage.json"))  # the browser's cookies, so a half-finished sign-in can continue
        (out / "results.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

        if cfg.get("journeys") and not need:
            guard["stayOnSite"] = True
            guard["blocked"].clear()
            emit({"type": "ready", "pages": [{"path": p["path"], "title": p.get("title"), "status": p.get("status")} for p in pages[:40] if not p.get("via")]})
            Journeys(context, base, same_origin, guard, out, page_timeout_ms).serve()
        browser.close()


def _first_visible(page, selectors, timeout_ms=2000):
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if loc.count() and loc.is_visible(timeout=timeout_ms):
                return loc
        except PlaywrightError:
            continue
    return None


def sign_in(context, base: str, login: dict, start_path: str, out: Path, rules: dict | None = None) -> dict:
    """Sign in with the test account. Returns {ok, reason, finalPath, screenshot}; never the credentials."""
    path = login.get("login_path") or start_path or "/"
    result = {"configured": True, "ok": False, "loginPath": path, "reason": None, "finalPath": None, "screenshot": None}
    page = context.new_page()
    page.on("dialog", lambda d: d.dismiss())
    try:
        page.goto(base + path, wait_until="load")
        try:
            page.wait_for_load_state("networkidle", timeout=3000)
        except PlaywrightError:
            pass
        phone_val = login.get("phone")
        pw_selectors = [login["password_field"]] if login.get("password_field") else ['input[type="password"]']
        pw = _first_visible(page, pw_selectors)
        if pw is None and rules and not phone_val:
            pw = _reveal_password(page, rules, pw_selectors)
        phone_selectors = ((rules or {}).get("walls") or {}).get("phone-login", {}).get("selectors") or []
        if pw is None and not phone_val and _first_visible(page, phone_selectors, timeout_ms=500) is not None:
            # A mobile-number sign-in: asking for a username and password again would never work.
            result["reason"] = f"{path} signs in with a mobile number and a one-time code, not a password, so the saved test sign-in can't be used."
            result["need"] = {"kind": "otp-login", "reason": result["reason"], "path": path, "stage": "sign-in"}
            return result
        if pw is None and not phone_val:
            result["reason"] = f"No password field found on {path}, even after switching to a password sign-in. The app may only sign in with an email code or another company. Set the login page, or the password field's selector."
            return result
        user = _first_visible(page, [login["username_field"]] if login.get("username_field") else list(USERNAME_GUESS))
        if user is None:
            result["reason"] = f"No username or mobile number field found on {path}. Set the username field's selector."
            return result
        user.fill(str(phone_val or login.get("username") or ""))
        if pw is not None and login.get("password"):
            pw.fill(login["password"])
        submit = _first_visible(page, [login["submit_button"]] if login.get("submit_button") else list(SUBMIT_GUESS), timeout_ms=1000)
        if submit is not None:
            submit.click()
        else:
            (pw or user).press("Enter")
        try:
            page.wait_for_load_state("load", timeout=15000)
            page.wait_for_load_state("networkidle", timeout=5000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(500)
        wall = look_for_wall(page, None, urlparse(page.url).path or "/", rules, kinds=("captcha", "otp")) if rules else None
        if wall:  # signed in so far, but the app wants a code or a CAPTCHA before it lets us in
            shot = out / "shot-wall.png"
            page.screenshot(path=str(shot), full_page=False)
            result["need"] = {**wall, "path": urlparse(page.url).path or "/", "stage": "sign-in", "screenshot": shot.name}
            result["reason"] = wall["reason"]
            return result
        body = " ".join((page.inner_text("body", timeout=5000) or "").split())
        if login.get("success_text"):
            ok = login["success_text"].lower() in body.lower()
            why = f'"{login["success_text"]}" did not appear after signing in.'
        else:
            still_asks = _first_visible(page, ['input[type="password"]'], timeout_ms=500) is not None
            ok = not still_asks
            why = "The login form was still shown after submitting: the username or password was refused."
        result["ok"] = ok
        result["reason"] = None if ok else why
        result["finalPath"] = (urlparse(page.url).path or "/") if ok else None
        shot = out / "shot-login.png"
        page.screenshot(path=str(shot), full_page=False)
        result["screenshot"] = shot.name
    except PlaywrightError as exc:
        result["reason"] = _short(str(exc).splitlines()[0] if str(exc) else "The login page could not be used.")
    finally:
        try:
            page.close()
        except PlaywrightError:
            pass
    return result


def _reveal_password(page, rules: dict, pw_selectors):
    """Apps often show an email box first and keep the password form behind "Use password instead". Click that
    (it only changes the sign-in screen), then look for the password field again."""
    patterns = (rules.get("walls") or {}).get("login", {}).get("passwordToggle") or []
    for tag in ("button", "a", '[role="button"]', '[role="tab"]', "label", "span"):
        try:
            for el in page.locator(tag).all()[:40]:
                label = (el.inner_text(timeout=300) or "").strip()
                if label and len(label) <= 60 and _matches(patterns, label) and el.is_visible():
                    el.click(timeout=2000)
                    page.wait_for_timeout(500)
                    found = _first_visible(page, pw_selectors, timeout_ms=1500)
                    if found is not None:
                        return found
        except PlaywrightError:
            continue
    return None


def provide_code(context, base: str, path: str, code: str, rules: dict, out: Path) -> dict:
    """Type the one-time code the owner gave into the page that asked for it. Same result shape as sign_in."""
    result = {"configured": True, "ok": False, "loginPath": path, "reason": None, "finalPath": None, "screenshot": None}
    page = context.new_page()
    page.on("dialog", lambda d: d.dismiss())
    try:
        page.goto(base + path, wait_until="load")
        try:
            page.wait_for_load_state("networkidle", timeout=3000)
        except PlaywrightError:
            pass
        field = _first_visible(page, (rules["walls"]["otp"].get("selectors") or []) + ['input[inputmode="numeric"]', 'input[type="text"]', 'input[type="tel"]'])
        if field is None:
            result["reason"] = f"{path} no longer asks for a code (the sign-in may have timed out). Sign in again."
            result["need"] = {"kind": "login", "reason": result["reason"], "path": path, "stage": "sign-in"}
            return result
        field.fill(code)
        submit = _first_visible(page, list(SUBMIT_GUESS), timeout_ms=1000)
        if submit is not None:
            submit.click()
        else:
            field.press("Enter")
        try:
            page.wait_for_load_state("load", timeout=15000)
            page.wait_for_load_state("networkidle", timeout=5000)
        except PlaywrightError:
            pass
        page.wait_for_timeout(500)
        wall = look_for_wall(page, None, urlparse(page.url).path or "/", rules, kinds=("captcha", "otp"))
        if wall:
            shot = out / "shot-wall.png"
            page.screenshot(path=str(shot), full_page=False)
            result["reason"] = "The code was not accepted, or the app asks for another one."
            result["need"] = {**wall, "reason": result["reason"], "path": urlparse(page.url).path or "/", "stage": "sign-in", "screenshot": shot.name}
        else:
            result["ok"], result["finalPath"] = True, urlparse(page.url).path or "/"
            shot = out / "shot-login.png"
            page.screenshot(path=str(shot), full_page=False)
            result["screenshot"] = shot.name
    except PlaywrightError as exc:
        result["reason"] = _short(str(exc).splitlines()[0] if str(exc) else "The code page could not be used.")
    finally:
        try:
            page.close()
        except PlaywrightError:
            pass
    return result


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

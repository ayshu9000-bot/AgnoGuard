"""A check that needs something only the owner has (a sign-in, a one-time code) stops and waits.

The browser crawler (it runs inside Docker) notices the wall using the rules in
needs_input_rules.json, saves where it stopped and exits. This module keeps that saved state in
backend/data/pauses/<run id>/ and hands it back, with what the owner provided, when the run is
continued. Values the owner types are held encrypted for one resume only and are never stored in
the database, the audit log or the evidence.
"""

import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

from .. import ai_client, ai_settings
from ..config import settings
from ..security import decrypt, encrypt

RULES: dict[str, Any] = json.loads(Path(__file__).with_name("needs_input_rules.json").read_text(encoding="utf-8"))
WALLS: dict[str, dict[str, Any]] = RULES["walls"]
_RUN_ID = re.compile(r"^[A-Za-z0-9_-]{1,40}$")
MAX_VALUE = 300
ACTIONS = ("provide", "use-saved", "skip")


class InputError(ValueError):
    pass


def crawler_rules() -> dict[str, Any]:
    """What the in-container crawler needs to recognise a wall. Data only."""
    return RULES


def fields_for(kind: str) -> list[dict[str, Any]]:
    return [dict(f) for f in WALLS.get(kind, {}).get("fields", [])]


_SECRET_HINT_RE = re.compile(r"(password|passwd|pwd|otp|pin|code|secret|token)", re.I)
_FIELD_NAME_RE = re.compile(r"[^a-zA-Z0-9_]+")


def _infer_fields_from_inputs(inputs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Deterministic fallback: derive user-facing questions directly from visible form inputs."""
    fields: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    for idx, inp in enumerate(inputs[:5], start=1):
        if not isinstance(inp, dict):
            continue
        itype = str(inp.get("type") or "text").lower()
        raw_name = str(inp.get("name") or inp.get("id") or "").strip()
        hint = " ".join(
            str(inp.get(k) or "") for k in ("labelText", "placeholder", "ariaLabel", "autocomplete", "name", "id")
        ).strip()
        hint_l = hint.lower()

        if itype == "password":
            name, label, secret = "password", "Password", True
        elif "otp" in hint_l or "one-time-code" in hint_l or "verification code" in hint_l:
            name, label, secret = "code", "One-time code", True
        elif itype == "tel" or any(w in hint_l for w in ("phone", "mobile", "contact number")):
            name, label, secret = "phone", "Mobile number", False
        elif itype == "email" or "email" in hint_l:
            name, label, secret = "username", "Email address", False
        else:
            clean = _FIELD_NAME_RE.sub("_", raw_name).strip("_").lower()[:32] or f"field_{idx}"
            label = str(inp.get("labelText") or inp.get("placeholder") or inp.get("ariaLabel") or raw_name or f"Input {idx}")[:60]
            name = clean
            secret = bool(_SECRET_HINT_RE.search(f"{name} {label}"))

        if name in seen_names:
            name = f"{name}_{idx}"
        seen_names.add(name)
        fields.append({"name": name, "label": label, "secret": secret})
    return fields


def analyze_ui_for_manual_input(
    kind: str,
    raw_reason: str,
    ui_context: dict[str, Any] | None,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Use AI (when configured) + DOM fallback to ask exact manual-input questions for the UI."""
    default_label = WALLS[kind]["label"]
    default_reason = " ".join(str(raw_reason or "").split())[:300] or f"The app asks for: {default_label.lower()}."
    default_fields = fields_for(kind)

    if kind == "captcha" or not isinstance(ui_context, dict):
        return default_label, default_reason, default_fields

    inputs = [i for i in (ui_context.get("inputs") or []) if isinstance(i, dict)]
    if not inputs and not ui_context.get("pageText"):
        return default_label, default_reason, default_fields

    if ai_settings.get_api_key():
        try:
            sys_prompt = (
                "You analyze a paused web/mobile UI screen and tell the user what manual inputs are needed to proceed. "
                "Never invent fields that are not on the screen. "
                'Return ONLY JSON: {"label":"...","reason":"...","fields":[{"name":"snake_case","label":"Human Question","secret":false}]}. '
                "Set secret=true for passwords, PINs, OTPs, or tokens."
            )
            usr_prompt = json.dumps(
                {
                    "detectedWall": kind,
                    "headings": ui_context.get("headings") or [],
                    "inputs": inputs[:8],
                    "buttons": ui_context.get("buttons") or [],
                    "pageText": str(ui_context.get("pageText") or "")[:500],
                },
                separators=(",", ":"),
            )
            raw_ai, _ = ai_client.chat(sys_prompt, usr_prompt, max_tokens=260, timeout_s=12)
            s, e = raw_ai.find("{"), raw_ai.rfind("}")
            if s != -1 and e > s:
                parsed = json.loads(raw_ai[s : e + 1])
                ai_fields: list[dict[str, Any]] = []
                for idx, f in enumerate((parsed.get("fields") or [])[:5], start=1):
                    if not isinstance(f, dict):
                        continue
                    fname = _FIELD_NAME_RE.sub("_", str(f.get("name") or f"field_{idx}")).strip("_").lower()[:32] or f"field_{idx}"
                    flabel = " ".join(str(f.get("label") or fname).split())[:80]
                    fsecret = bool(f.get("secret")) or bool(_SECRET_HINT_RE.search(f"{fname} {flabel}"))
                    ai_fields.append({"name": fname, "label": flabel, "secret": fsecret})
                if ai_fields:
                    ai_label = " ".join(str(parsed.get("label") or default_label).split())[:60]
                    ai_reason = " ".join(str(parsed.get("reason") or default_reason).split())[:300]
                    return ai_label, ai_reason, ai_fields
        except Exception:
            pass

    inferred = _infer_fields_from_inputs(inputs)
    if inferred:
        return default_label, default_reason, inferred
    return default_label, default_reason, default_fields


def need_from_crawler(raw: Any) -> dict[str, Any] | None:
    """The crawler's report, cleaned: the kind must be a known one and every text is bounded."""
    if not isinstance(raw, dict) or raw.get("kind") not in WALLS:
        return None
    kind = str(raw["kind"])
    path = str(raw.get("path") or "/")
    label, reason, fields = analyze_ui_for_manual_input(kind, str(raw.get("reason") or ""), raw.get("uiContext"))
    return {
        "kind": kind,
        "label": label,
        "reason": reason,
        "path": path if path.startswith("/") and not path.startswith("//") else "/",
        "stage": "sign-in" if raw.get("stage") == "sign-in" else "crawl",
        "fields": fields,
        "help": WALLS[kind].get("help"),
        "screenshot": raw.get("screenshot") if raw.get("screenshot") == "shot-wall.png" else None,
        "pagesDone": int(raw.get("pagesDone") or 0),
        "pagesWaiting": int(raw.get("pagesWaiting") or 0),
    }


# ── Saved state ──────────────────────────────────────────────────────────────
def pause_dir(run_id: str) -> Path:
    if not _RUN_ID.match(run_id):
        raise InputError("Bad run id.")
    return settings.pauses_dir / run_id


def save_pause(run_id: str, out_dir: Path) -> None:
    """Keep the crawler's output folder (pages done, what is left, screenshots, the browser's cookies).
    The cookies are a live session, so they are stored encrypted."""
    dest = pause_dir(run_id) / "out"
    shutil.rmtree(pause_dir(run_id), ignore_errors=True)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(out_dir, dest)
    storage = dest / "storage.json"
    if storage.is_file():
        (dest / "storage.enc").write_text(encrypt(storage.read_text(encoding="utf-8")), encoding="utf-8")
        storage.unlink()


def restore(run_id: str, dest: Path) -> bool:
    """Put the saved folder back (cookies decrypted) in `dest`, to be copied into the new browser."""
    src = pause_dir(run_id) / "out"
    if not (src / "pause.json").is_file():
        return False
    shutil.copytree(src, dest, dirs_exist_ok=True)
    enc = dest / "storage.enc"
    if enc.is_file():
        plain = decrypt(enc.read_text(encoding="utf-8"))
        enc.unlink()
        if plain:
            (dest / "storage.json").write_text(plain, encoding="utf-8")
    return True


def has_saved_state(run_id: str) -> bool:
    try:
        return (pause_dir(run_id) / "out" / "pause.json").is_file()
    except InputError:
        return False


def clear(run_id: str) -> None:
    try:
        shutil.rmtree(pause_dir(run_id), ignore_errors=True)
    except InputError:
        pass


def purge_expired() -> int:
    """Delete saved pauses older than AGNOGUARD_PAUSE_KEEP_HOURS."""
    root = settings.pauses_dir
    if not root.is_dir():
        return 0
    limit = time.time() - settings.pause_keep_hours * 3600
    removed = 0
    for d in root.iterdir():
        if d.is_dir() and d.stat().st_mtime < limit:
            shutil.rmtree(d, ignore_errors=True)
            removed += 1
    return removed


# ── What the owner provides ──────────────────────────────────────────────────
def check_values(
    kind: str,
    values: dict[str, Any],
    expected_fields: list[dict[str, Any]] | None = None,
) -> dict[str, str]:
    """Validate against the wall's actual prompted fields (falling back to static rule fields). Raises InputError."""
    raw_fields = expected_fields if expected_fields else fields_for(kind)
    wanted = {f["name"]: f for f in raw_fields if isinstance(f, dict) and f.get("name")}
    clean: dict[str, str] = {}
    for name, value in (values or {}).items():
        if name not in wanted:
            raise InputError(f"Unexpected field: {name}.")
        text = str(value or "").strip()
        if not text:
            continue
        if len(text) > MAX_VALUE or any(c in text for c in "\r\n\x00"):
            raise InputError(f"{wanted[name]['label']} must be a single line of at most {MAX_VALUE} characters.")
        clean[name] = text
    missing = [f["label"] for f in wanted.values() if f["name"] not in clean]
    if missing:
        raise InputError("Missing: " + ", ".join(missing) + ".")
    return clean


def store_input(run_id: str, values: dict[str, str]) -> None:
    path = pause_dir(run_id) / "input.enc"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(encrypt(json.dumps(values)), encoding="utf-8")


def take_input(run_id: str) -> dict[str, str]:
    """What was provided for this resume. Read once, then deleted."""
    path = pause_dir(run_id) / "input.enc"
    if not path.is_file():
        return {}
    try:
        data = json.loads(decrypt(path.read_text(encoding="utf-8")) or "{}")
    except ValueError:
        data = {}
    path.unlink(missing_ok=True)
    return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else {}

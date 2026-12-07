"""API Action Agent: follows real links between calls, read-only.

From the OpenAPI spec it finds pairs like  GET /products  ->  GET /products/{id}.
It calls the list, takes a real id from the answer, and calls the item with it, the way a
client would. Fixed code, no AI: the spec decides the calls, the answers decide the result.

Rules: GET only. Never sends a body. At most MAX_CHAINS chains, one call per step, a short
timeout. A list with no records is skipped, not passed. Creating and deleting data (POST then
DELETE) arrives later and will need approval.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from ..redact import redact
from ..base import ResultData

MAX_CHAINS = 10
MAX_SPEC_BYTES = 20 * 1024 * 1024
LIST_KEYS = ("items", "data", "results", "records", "content")
PARAM = re.compile(r"\{([^{}/]+)\}$")


@dataclass(frozen=True)
class Chain:
    list_path: str
    item_path: str  # ends with {param}
    param: str


def load_spec(location: str, is_file: bool, timeout: float, headers: dict[str, str]) -> dict[str, Any] | None:
    """The spec as a dict, or None if it can't be read as JSON."""
    try:
        if is_file:
            p = Path(location)
            if p.stat().st_size > MAX_SPEC_BYTES:
                return None
            raw = p.read_text(encoding="utf-8", errors="replace")
        else:
            r = httpx.get(location, headers=headers, timeout=min(timeout, 10), follow_redirects=False)
            if r.status_code != 200 or len(r.content) > MAX_SPEC_BYTES:
                return None
            raw = r.text
        doc = json.loads(raw)
    except (OSError, ValueError, httpx.HTTPError):
        return None
    return doc if isinstance(doc, dict) else None


def find_chains(spec: dict[str, Any]) -> list[Chain]:
    """GET list + GET item pairs. Paths with other parameters in the list part are left out."""
    paths = spec.get("paths")
    if not isinstance(paths, dict):
        return []

    def has_get(p: str) -> bool:
        return isinstance(paths.get(p), dict) and "get" in paths[p]

    chains = []
    for path in sorted(paths):
        m = PARAM.search(path)
        if not m or not has_get(path):
            continue
        list_path = path[: m.start()].rstrip("/")
        if list_path and "{" not in list_path and has_get(list_path):
            chains.append(Chain(list_path, path, m.group(1)))
    return chains[:MAX_CHAINS]


def _first_id(body: Any, param: str) -> str | None:
    rows = body
    if isinstance(body, dict):
        rows = next((body[k] for k in LIST_KEYS if isinstance(body.get(k), list)), None)
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        return None
    first = rows[0]
    for key in (param, "id", "uuid", "_id"):
        v = first.get(key)
        if isinstance(v, (str, int)) and not isinstance(v, bool) and re.fullmatch(r"[\w.-]{1,100}", str(v)):
            return str(v)
    return None


def run_chains(client: httpx.Client, base: str, chains: list[Chain]) -> list[ResultData]:
    out: list[ResultData] = []
    for c in chains:
        name = f"Follow {c.list_path} to {c.item_path}"
        try:
            r1 = client.get(base + c.list_path)
            if r1.status_code != 200:
                out.append(ResultData(name, "failed", "medium", "chain-list", f"The list did not answer 200.", "200", f"{r1.status_code}", f"curl {base}{c.list_path}"))
                continue
            rid = _first_id(r1.json(), c.param)
            if rid is None:
                out.append(ResultData(name, "skipped", description="The list has no records, or no id to follow."))
                continue
            url = base + c.item_path.replace("{" + c.param + "}", rid)
            r2 = client.get(url)
            if r2.status_code != 200:
                out.append(ResultData(name, "failed", "medium", "chain-item", f"An id from the list was not found when requested.", "200", f"{r2.status_code}", f"curl {url}"))
                continue
            got = r2.json()
            if isinstance(got, dict) and (cid := next((got[k] for k in (c.param, "id", "uuid", "_id") if k in got), None)) is not None and str(cid) != rid:
                out.append(ResultData(name, "failed", "medium", "chain-mismatch", "The item returned has a different id.", rid, redact(str(cid)), f"curl {url}"))
                continue
            out.append(ResultData(name, "passed", description=f"Used id {rid} from the list."))
        except (httpx.HTTPError, ValueError) as exc:
            out.append(ResultData(name, "error", error=redact(str(exc))[:300]))
    return out

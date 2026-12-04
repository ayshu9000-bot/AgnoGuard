"""Self-healing locator and step repair helpers for AgnoGuard UI testing.

Implements the Plan-Act-Verify repair loop: when a deterministic Playwright or
Mobile UIAutomator/Maestro step fails, the healer inspects the live accessibility
or DOM candidates and proposes a safe replacement locator without ever bypassing
AgnoGuard's safety rules.
"""

from __future__ import annotations

import difflib
import json
import logging
from typing import Any

from ... import ai_client, ai_settings

log = logging.getLogger(__name__)


def _best_fuzzy_match(target: str, candidates: list[dict[str, Any]]) -> dict[str, Any] | None:
    target_l = target.strip().lower()
    if not target_l or not candidates:
        return None
    best: dict[str, Any] | None = None
    best_score = 0.0
    for c in candidates:
        label = str(c.get("label") or "").strip().lower()
        rid = str(c.get("resourceId") or "").strip().lower()
        score = max(
            difflib.SequenceMatcher(None, target_l, label).ratio() if label else 0.0,
            difflib.SequenceMatcher(None, target_l, rid).ratio() if rid else 0.0,
        )
        if target_l in label or label in target_l:
            score = max(score, 0.85)
        if score > best_score:
            best_score = score
            best = c
    return best if best_score >= 0.62 else None


def heal_mobile_step(
    failed_label: str,
    error_msg: str,
    safe_candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Propose a safe replacement UI element from live screen candidates.

    `safe_candidates` must already be filtered by `SafetyGuard` (`check_element_safety`).
    """
    if not safe_candidates:
        return None, None

    if ai_settings.get_api_key():
        try:
            compact = [
                {"id": c.get("id"), "label": c.get("label"), "resourceId": c.get("resourceId")}
                for c in safe_candidates[:20]
            ]
            sys_prompt = (
                "You are a UI test self-healer. Pick the single safest matching replacement element ID "
                'from candidates. Return ONLY JSON: {"id": "...", "reason": "..."}'
            )
            usr_prompt = (
                f"Failed element: {failed_label}\nError: {error_msg}\n"
                f"Safe candidates: {json.dumps(compact, separators=(',', ':'))}"
            )
            raw, _ = ai_client.chat(sys_prompt, usr_prompt, max_tokens=120, timeout_s=12)
            s, e = raw.find("{"), raw.rfind("}")
            if s != -1 and e > s:
                parsed = json.loads(raw[s : e + 1])
                picked_id = parsed.get("id")
                match = next((c for c in safe_candidates if c.get("id") == picked_id), None)
                if match:
                    return match, str(parsed.get("reason") or "AI-healed locator")[:160]
        except Exception as exc:
            log.debug("AI mobile heal fallback to fuzzy matcher: %s", exc)

    fuzzy = _best_fuzzy_match(failed_label, safe_candidates)
    if fuzzy:
        return fuzzy, f"Fuzzy-matched replacement '{fuzzy.get('label')}'"
    return None, None


def heal_web_selector(
    failed_selector: str,
    error_msg: str,
    safe_dom_candidates: list[dict[str, Any]],
) -> tuple[dict[str, Any] | None, str | None]:
    """Propose a safe replacement web DOM candidate when a Playwright locator breaks."""
    return heal_mobile_step(failed_selector, error_msg, safe_dom_candidates)

"""UI testing: options, result rules, screenshots and the browser container's limits."""

import struct
import zlib
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.sandbox import docker
from app.testing.adapters.ui_adapter import UiTestOptions, _store_screenshots, browser_url, to_results


def _png() -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + chunk(b"IEND", b"")


def test_options_and_limits():
    o = UiTestOptions.model_validate({})
    assert (o.max_pages, o.max_depth, o.max_seconds, o.start_path) == (15, 3, 180, "/")
    for bad in ({"maxPages": 51}, {"maxSeconds": 601}, {"maxDepth": 6}, {"startPath": "http://evil"}, {"startPath": "//evil"}):
        with pytest.raises(ValidationError):
            UiTestOptions.model_validate(bad)


def test_live_localhost_is_reached_through_docker_desktop():
    assert browser_url("http://localhost:3000") == "http://host.docker.internal:3000"
    assert browser_url("http://127.0.0.1:8080/app") == "http://host.docker.internal:8080/app"
    assert browser_url("https://staging.example.com") == "https://staging.example.com"


def test_browser_container_is_locked_down():
    args = docker.browser_args("agnoguard-ui-x", "prd_1", "agnoguard-prd_1-mysql")
    joined = " ".join(args)
    assert "--cap-drop ALL" in joined and "--cap-add" not in joined
    assert "--security-opt no-new-privileges" in joined and "--user pwuser" in joined
    assert "--network container:agnoguard-prd_1-mysql" in joined
    assert not any(a in args for a in ("--volume", "-v", "--mount", "--privileged", "--publish"))
    assert docker.BROWSER_IMAGE in args and "latest" not in docker.BROWSER_IMAGE  # pinned
    assert "--network" not in docker.browser_args("n", "p", None)


PAGES = {
    "pages": [
        {"path": "/", "status": 200, "title": "Shop", "loadMs": 120, "links": 4, "forms": 1, "screenshot": "shot-01.png",
         "consoleErrors": [], "pageErrors": [], "failedRequests": [{"url": "https://cdn.other/x.js", "error": "net::ERR", "sameOrigin": False}]},
        {"path": "/cart", "status": 500, "loadMs": 40, "linkedFrom": "/", "screenshot": "shot-02.png", "consoleErrors": [], "pageErrors": [], "failedRequests": []},
        {"path": "/product", "status": 200, "loadMs": 90, "screenshot": "shot-03.png",
         "consoleErrors": ["Failed to load resource"], "pageErrors": ["TypeError: x is undefined"],
         "failedRequests": [{"url": "http://localhost/api/price", "status": 404, "sameOrigin": True}]},
        {"path": "/gone", "error": "net::ERR_CONNECTION_REFUSED", "loadMs": 5, "consoleErrors": [], "pageErrors": [], "failedRequests": []},
    ],
    "skipped": {"external": 3, "stateful": ["/logout"], "files": 1, "overLimit": 7},
    "stoppedBy": "maxPages",
}


def test_result_rules():
    results, summary = to_results(PAGES, {"shot-01.png": {"name": "ui-shot-01.png"}})
    by = {r.name: r for r in results}

    home = by["Page /"]
    assert home.status == "passed" and home.screenshot == "ui-shot-01.png"  # other sites' failures don't count
    assert "Other sites (not counted): 1" in (home.error or "")
    assert (by["Page /cart"].status, by["Page /cart"].severity, by["Page /cart"].code) == ("failed", "high", "UI-HTTP")
    assert "linked from /" in by["Page /cart"].actual
    product = by["Page /product"]
    assert (product.status, product.severity, product.code) == ("failed", "medium", "UI-JS")
    assert "TypeError: x is undefined" in product.error and "404  http://localhost/api/price" in product.error
    assert (by["Page /gone"].status, by["Page /gone"].severity) == ("failed", "high")

    # Nothing untested is reported as a pass.
    assert by["Forms"].status == "skipped" and by["Links not opened"].status == "skipped" and "/logout" in by["Links not opened"].description
    assert by["Pages not visited"].status == "inconclusive"
    assert summary["pages"] == 4 and summary["brokenPages"] == 2 and summary["jsErrors"] == 1 and summary["failedRequests"] == 1
    assert summary["passed"] == 1 and summary["failed"] == 3


def test_only_real_pngs_become_evidence(tmp: Path, monkeypatch):
    from app.testing import evidence

    monkeypatch.setattr(evidence, "evidence_root", lambda: tmp / "evidence")
    out = tmp / "out"
    out.mkdir()
    (out / "shot-01.png").write_bytes(_png())
    (out / "shot-02.png").write_bytes(b"<script>alert(1)</script>")  # not a PNG
    pages = [{"path": "/", "screenshot": "shot-01.png"}, {"path": "/x", "screenshot": "shot-02.png"}, {"path": "/y", "screenshot": "../../secret.png"}]
    stored = _store_screenshots("run_0123456789ab", out, pages)
    assert list(stored) == ["shot-01.png"] and stored["shot-01.png"]["kind"] == "screenshot"

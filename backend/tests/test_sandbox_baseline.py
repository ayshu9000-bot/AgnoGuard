"""Hardening baseline: every container AgnoGuard starts must carry the same minimum limits."""

from pathlib import Path

import pytest

from app import pgsetup, reports
from app.sandbox import docker

NET = "agnoguard-prd_x-net"

BUILDERS = {
    "app": lambda: docker.run_args("img", "a", "prd_x", [3000], {}, network=NET),
    "service": lambda: docker.service_args("redis", "r", "prd_x", [3000], {}, {}, None, NET),
    "relay": lambda: docker.relay_args("relay", "prd_x", [3000]),
    "browser": lambda: docker.browser_args("b", "prd_x", "app"),
    "gateway": lambda: docker.gateway_args("g", "prd_x"),
    "browser-use": lambda: docker.agent_args("bu", "prd_x", NET),
    "scanner": lambda: docker.scanner_args("s", "prd_x", "img", ["scan"], network="none"),
    "egress-proxy": lambda: docker.egress_proxy_args("p", "prd_x"),
    "pdf": lambda: reports.pdf_args("pdf"),
    "postgres": lambda: pgsetup.create_args(Path("x.env")),
}


@pytest.mark.parametrize("name", BUILDERS)
def test_container_baseline(name):
    joined = " ".join(BUILDERS[name]())
    for flag in ("--cap-drop ALL", "--security-opt no-new-privileges", "--memory ", "--pids-limit "):
        assert flag in joined, f"{name}: missing {flag}"
    for bad in ("--privileged", "docker.sock", "--network host", "--pid host", "--ipc host", "--cap-add ALL", "--cap-add SYS_ADMIN"):
        assert bad not in joined, f"{name}: forbidden {bad}"
    assert "type=bind" not in joined and "--volume" not in joined and " -v " not in joined, f"{name}: host mount"

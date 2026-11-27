"""Sandbox runtime selection: Docker's default or gVisor. No Docker needed."""

import pytest

from app.config import settings
from app.sandbox import docker, runtimes

GV = ["--runtime", "runsc"]
BOTH = {"runc", "runsc"}

# Containers that run untrusted code, as (builder, depends on Docker networking).
UNTRUSTED = {
    "app": (lambda: docker.run_args("img", "a", "prd_x", [3000], {}, network="net"), False),
    "app-with-database": (lambda: docker.run_args("img", "a", "prd_x", [3000], {}, network_of="db"), True),
    "database": (lambda: docker.service_args("redis", "r", "prd_x", [3000], {}, {}, None, "net"), True),
    "ui-browser": (lambda: docker.browser_args("b", "prd_x", "app"), True),
    "browser-use": (lambda: docker.agent_args("bu", "prd_x", "net"), True),
}


def _has_gvisor(args: list[str]) -> bool:
    return " ".join(GV) in " ".join(args)


def _use(monkeypatch, mode: str, installed: set[str]) -> None:
    monkeypatch.setattr(settings, "sandbox_runtime", mode)
    monkeypatch.setattr(docker, "installed_runtimes", lambda: installed)


def test_select():
    assert runtimes.select("docker", BOTH) == []
    assert runtimes.select("auto", BOTH) == GV
    assert runtimes.select("auto", {"runc"}) == []
    assert runtimes.select("auto", set()) == []
    assert runtimes.select("auto", BOTH, needs_docker_networking=True) == []
    assert runtimes.select("gvisor", BOTH, needs_docker_networking=True) == GV
    with pytest.raises(runtimes.RuntimeUnavailable):
        runtimes.select("gvisor", {"runc"})


def test_the_default_mode_never_asks_docker(monkeypatch):
    monkeypatch.setattr(settings, "sandbox_runtime", "docker")
    monkeypatch.setattr(docker, "installed_runtimes", lambda: pytest.fail("asked Docker"))
    for build, _ in UNTRUSTED.values():
        assert "--runtime" not in build()


@pytest.mark.parametrize("name", UNTRUSTED)
def test_auto_uses_gvisor_only_where_compatible(monkeypatch, name):
    build, needs_networking = UNTRUSTED[name]
    _use(monkeypatch, "auto", BOTH)
    assert _has_gvisor(build()) is not needs_networking


@pytest.mark.parametrize("name", UNTRUSTED)
def test_required_gvisor_never_falls_back(monkeypatch, name):
    build, _ = UNTRUSTED[name]
    _use(monkeypatch, "gvisor", BOTH)
    assert _has_gvisor(build())
    _use(monkeypatch, "gvisor", {"runc"})
    with pytest.raises(docker.DockerError, match="gVisor is required"):
        build()


def test_runtime_flags_come_before_the_image(monkeypatch):
    _use(monkeypatch, "gvisor", BOTH)
    for build, image in ((UNTRUSTED["app"][0], "img"), (UNTRUSTED["browser-use"][0], docker.BROWSER_USE_IMAGE)):
        args = build()
        assert args.index("--runtime") < args.index(image)


def test_trusted_helpers_and_scanners_stay_on_the_default_runtime(monkeypatch):
    _use(monkeypatch, "gvisor", {"runc"})  # would raise if any of these asked
    for args in (
        docker.relay_args("relay", "prd_x", [3000]),
        docker.gateway_args("g", "prd_x"),
        docker.egress_proxy_args("p", "prd_x"),
        docker.scanner_args("s", "prd_x", "img", ["scan"], network="none"),
    ):
        assert "--runtime" not in args


@pytest.mark.parametrize(("code", "stdout", "expected"), [(0, '{"runc":{},"runsc":{}}', BOTH), (1, "", set()), (0, "not json", set())])
def test_installed_runtimes_reads_docker_info(monkeypatch, code, stdout, expected):
    monkeypatch.setattr(docker, "_runtimes_cache", (0.0, set()))
    monkeypatch.setattr(docker, "run", lambda args, timeout=60: type("Out", (), {"returncode": code, "stdout": stdout})())
    assert docker.installed_runtimes() == expected

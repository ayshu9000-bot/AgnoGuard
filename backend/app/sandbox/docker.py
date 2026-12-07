"""Thin, fixed-argument wrapper around the Docker CLI. No shell, no user-supplied flags."""

import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

from ..config import settings
from ..testing.adapters.base import tool_env
from . import runtimes

LABEL = "agnoguard.sandbox"
# Which AgnoGuard installation owns a container (by data dir), so cleanup never touches another one's.
INSTANCE_LABEL = "agnoguard.instance"
INSTANCE = hashlib.sha256(str(settings.data_dir.resolve()).encode()).hexdigest()[:12]
_WINDOWS_CLI = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "resources" / "bin" / "docker.exe"

_cache_lock = threading.Lock()
_cache: tuple[float, str | None, str] = (0.0, None, "")


class DockerError(Exception):
    pass


# The CLI finds its plugins (buildx) and config through these; nothing secret is passed.
_DOCKER_ENV_KEEP = ("ProgramFiles", "ProgramData", "ProgramW6432", "DOCKER_HOST", "DOCKER_CONFIG", "DOCKER_CONTEXT", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY")


def env(extra: dict[str, str] | None = None) -> dict[str, str]:
    base = {k: os.environ[k] for k in _DOCKER_ENV_KEEP if k in os.environ}
    result = tool_env({**base, **(extra or {})})
    exe = cli()
    if exe:  # helpers such as docker-credential-desktop live next to the CLI
        result["PATH"] = os.pathsep.join([str(Path(exe).parent), result.get("PATH", "")])
    return result


def cli() -> str | None:
    if settings.docker_path:
        return settings.docker_path if Path(settings.docker_path).exists() else None
    found = shutil.which("docker")
    if found:
        return found
    return str(_WINDOWS_CLI) if _WINDOWS_CLI.exists() else None


def status() -> tuple[bool, str]:
    """(available, detail). Cached for 15 s so status checks stay cheap."""
    global _cache
    with _cache_lock:
        checked, version, detail = _cache
        if time.monotonic() - checked < 15:
            return version is not None, detail
    exe = cli()
    if exe is None:
        result: tuple[str | None, str] = (None, "Docker not installed")
    else:
        try:
            out = subprocess.run([exe, "version", "--format", "{{.Server.Version}}"], capture_output=True, text=True, timeout=10, env=env())
            ver = out.stdout.strip()
            result = (ver, f"Docker {ver}") if out.returncode == 0 and ver else (None, "Docker not running")
        except (OSError, subprocess.TimeoutExpired):
            result = (None, "Docker not running")
    with _cache_lock:
        _cache = (time.monotonic(), result[0], result[1])
    return result[0] is not None, result[1]


def reset_status_cache() -> None:
    global _cache
    with _cache_lock:
        _cache = (0.0, None, "")


def _exe() -> str:
    exe = cli()
    if exe is None:
        raise DockerError("Docker not installed")
    return exe


def run(args: list[str], timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run([_exe(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env())


_runtimes_cache: tuple[float, set[str]] = (0.0, set())


def installed_runtimes() -> set[str]:
    """Runtime names the Docker engine offers. Empty if it can't be asked. Cached for 60 s once known."""
    global _runtimes_cache
    checked, names = _runtimes_cache
    if names and time.monotonic() - checked < 60:
        return names
    try:
        out = run(["info", "--format", "{{json .Runtimes}}"], timeout=15)
        found = set(json.loads(out.stdout)) if out.returncode == 0 else set()
    except (DockerError, OSError, subprocess.TimeoutExpired, ValueError, TypeError):
        found = set()
    _runtimes_cache = (time.monotonic(), found)
    return found


def runtime_flags(*, needs_docker_networking: bool = False) -> list[str]:
    """Runtime flags for a container that runs untrusted code (see runtimes.select)."""
    mode = settings.sandbox_runtime
    if mode == "docker":
        return []
    try:
        return runtimes.select(mode, installed_runtimes(), needs_docker_networking=needs_docker_networking)
    except runtimes.RuntimeUnavailable as exc:
        raise DockerError(str(exc)) from exc


def build_args(context: Path, dockerfile: Path, image: str, product_id: str) -> list[str]:
    return [
        "build",
        "--file", str(dockerfile),
        "--tag", image,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--pull",
        "--progress", "plain",
        str(context),
    ]  # fmt: skip


# ── No internet for running sandboxes ────────────────────────────────────────
# The app and its databases sit on a per-sandbox Docker network marked --internal: no route out,
# no DNS for outside names. Docker can't publish ports from such a network, so a tiny relay
# (socat, pinned) on the normal network forwards 127.0.0.1:<port> to the app, inbound only.
RELAY_IMAGE = "alpine/socat:1.8.0.0@sha256:a6be4c0262b339c53ddad723cdd178a1a13271e1137c65e27f90a08c16de02b8"
APP_ALIAS = "app"  # the app's name on the sandbox network


def network_name(product_id: str) -> str:
    return f"agnoguard-{product_id.lower()}-net"


def create_network(product_id: str) -> str:
    name = network_name(product_id)
    run(["network", "rm", name], timeout=30)  # a leftover from an earlier run
    out = run(["network", "create", "--internal", "--label", f"{LABEL}={product_id}", "--label", f"{INSTANCE_LABEL}={INSTANCE}", name])
    if out.returncode != 0:
        raise DockerError("Couldn't create the sandbox network")
    return name


def _network_flags(network: str | None, network_of: str | None, ports: list[int]) -> list[str]:
    if network_of:  # share the network of the container that holds it (the first database)
        return ["--network", f"container:{network_of}"]
    if network:  # no internet: the internal network, reachable only through the relay
        return ["--network", network, "--network-alias", APP_ALIAS]
    return [arg for port in ports for arg in ("--publish", f"127.0.0.1::{port}")]


def relay_args(name: str, product_id: str, ports: list[int]) -> list[str]:
    """`docker run` for the relay: one socat per app port, same port number, to the app. No root,
    no capabilities, read-only, 64 MB. It runs only this fixed command."""
    forwards = " & ".join(f"socat TCP-LISTEN:{p},fork,reuseaddr TCP:{APP_ALIAS}:{p}" for p in ports)
    args = [
        "run", "--detach",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--user", "65534:65534",
        "--sysctl", "net.ipv4.ip_unprivileged_port_start=0",  # listen on the app's own port numbers without root
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--read-only",
        "--memory", "64m", "--memory-swap", "64m",
        "--cpus", "0.25",
        "--pids-limit", "64",
        "--restart", "no",
        "--entrypoint", "sh",
    ]  # fmt: skip
    for port in ports:
        args += ["--publish", f"127.0.0.1::{port}"]
    return [*args, RELAY_IMAGE, "-c", f"{forwards} & wait"]


def run_args(
    image: str,
    name: str,
    product_id: str,
    ports: list[int],
    env: dict[str, str],
    env_file: Path | None = None,
    network_of: str | None = None,
    volumes: dict[str, str] | None = None,
    network: str | None = None,
) -> list[str]:
    """`docker run` with the sandbox limits. The app gets no host mounts and no host secrets;
    ports are published on 127.0.0.1 only, so nothing outside this machine can reach it."""
    args = [
        "run", "--detach",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--memory", settings.sandbox_memory,
        "--memory-swap", settings.sandbox_memory,
        "--cpus", settings.sandbox_cpus,
        "--pids-limit", str(settings.sandbox_pids),
        "--cap-drop", "ALL",
        "--cap-add", "CHOWN", "--cap-add", "SETUID", "--cap-add", "SETGID", "--cap-add", "NET_BIND_SERVICE",
        "--security-opt", "no-new-privileges",
        "--restart", "no",
    ]  # fmt: skip
    args += runtime_flags(needs_docker_networking=network_of is not None)
    args += _network_flags(network, network_of, ports)
    for volume, target in (volumes or {}).items():  # Docker volumes (database sockets), never host folders
        args += ["--mount", f"type=volume,source={volume},target={target}"]
    if env_file is not None:  # the owner's settings: from a file, so values never appear in process lists
        args += ["--env-file", str(env_file)]
    for key, value in env.items():  # AgnoGuard's own (PORT, HOST): last, so they win
        args += ["--env", f"{key}={value}"]
    return [*args, image]


def service_args(
    image: str, name: str, product_id: str, publish: list[int], env: dict[str, str], volumes: dict[str, str], network_of: str | None, network: str | None = None
) -> list[str]:
    """`docker create` for a database next to the app. Same limits as the app, except the few extra
    capabilities database entrypoints need to set up their data folder and drop to their own user."""
    args = [
        "create",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--memory", "512m", "--memory-swap", "512m",
        "--cpus", "0.5",
        "--pids-limit", "256",
        "--cap-drop", "ALL",
        "--cap-add", "CHOWN", "--cap-add", "SETUID", "--cap-add", "SETGID", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
        "--security-opt", "no-new-privileges",
        "--restart", "no",
    ]  # fmt: skip
    args += runtime_flags(needs_docker_networking=True)  # the app joins the first database's network
    args += _network_flags(network, network_of, publish)
    for volume, target in volumes.items():
        args += ["--mount", f"type=volume,source={volume},target={target}"]
    for key, value in env.items():
        args += ["--env", f"{key}={value}"]
    return [*args, image]


def remove_all(product_id: str) -> None:
    """Every container and volume of one product's sandbox (app + databases)."""
    out = run(["ps", "--all", "--quiet", "--filter", f"label={LABEL}={product_id}", "--filter", f"label={INSTANCE_LABEL}={INSTANCE}"])
    ids = [c for c in out.stdout.split() if c]
    if ids:
        run(["rm", "--force", "--volumes", *ids], timeout=120)
    vols = run(["volume", "ls", "--quiet", "--filter", f"label={LABEL}={product_id}"])
    names = [v for v in vols.stdout.split() if v]
    if names:
        run(["volume", "rm", "--force", *names], timeout=60)
    nets = run(["network", "ls", "--quiet", "--filter", f"label={LABEL}={product_id}", "--filter", f"label={INSTANCE_LABEL}={INSTANCE}"])
    for net in [n for n in nets.stdout.split() if n]:
        run(["network", "rm", net], timeout=30)


def create_volume(name: str, product_id: str) -> None:
    run(["volume", "create", "--label", f"{LABEL}={product_id}", "--label", f"{INSTANCE_LABEL}={INSTANCE}", name])


def remove_secret_file(path: Path, attempts: int = 6, wait_s: float = 0.25) -> bool:
    """Delete a file that held secrets. On Windows it can be locked for a moment right after Docker read it
    (antivirus, Docker Desktop), which must not fail the build: retry, and if it is still locked, blank it so
    nothing secret stays on disk. True if the file is gone."""
    import time  # noqa: PLC0415

    for _ in range(attempts):
        try:
            path.unlink(missing_ok=True)
            return True
        except PermissionError:
            time.sleep(wait_s)
    try:
        path.write_text("", encoding="utf-8")
    except OSError:
        pass
    return False


def write_env_file(path: Path, values: dict[str, str]) -> Path:
    """Docker env-file format: NAME=value per line (values are single-line, validated on save)."""
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    return path


def published_ports(container: str) -> dict[int, int]:
    """container port -> host port."""
    out = run(["port", container])
    mapping: dict[int, int] = {}
    for line in out.stdout.splitlines():
        # e.g. "3000/tcp -> 127.0.0.1:49153"
        left, _, right = line.partition(" -> ")
        if left.split("/")[0].isdigit() and right.rsplit(":", 1)[-1].isdigit() and right.startswith("127.0.0.1"):
            mapping[int(left.split("/")[0])] = int(right.rsplit(":", 1)[-1])
    return mapping


def sandbox_containers(product_id: str) -> list[str]:
    """Names of this product's running sandbox containers (app and databases)."""
    out = run(["ps", "--filter", f"label={LABEL}={product_id}", "--filter", f"label={INSTANCE_LABEL}={INSTANCE}", "--format", "{{.Names}}"])
    return [c for c in out.stdout.split() if c]


def publisher_of(product_id: str, host_port: int) -> tuple[str, int] | None:
    """(container, container port) that publishes `host_port` for this product's sandbox.

    The app's ports are published by the app itself, or by its first database when it has one
    (they share one network). A browser joining that container's network reaches the app at
    localhost:<container port>, without going through the host."""
    for name in sandbox_containers(product_id):
        for inner, outer in published_ports(name).items():
            if outer == host_port:
                return name, inner
    return None


# The browser image: Microsoft's Playwright image (Python + Chromium, pinned by digest) plus the
# matching Python package, which that image doesn't include. Built once, locally. Changing either
# pin is a deliberate upgrade; the two versions must match.
PLAYWRIGHT_VERSION = "1.49.1"
BROWSER_BASE = (
    f"mcr.microsoft.com/playwright/python:v{PLAYWRIGHT_VERSION}-jammy"
    "@sha256:a34c7c0c74cc5c94f39bedbee2cb220b1e0c0408c78610eade5ab1db32c3294f"
)
BROWSER_IMAGE = f"agnoguard/ui-browser:{PLAYWRIGHT_VERSION}"
BROWSER_DOCKERFILE = (
    f"FROM {BROWSER_BASE}\n"
    f"RUN pip install --no-cache-dir --break-system-packages playwright=={PLAYWRIGHT_VERSION} "
    "&& python -c \"import playwright.sync_api\"\n"
)


def browser_build_args(context: Path) -> list[str]:
    """`docker build` for the browser image. `context` holds only the generated Dockerfile."""
    return ["build", "--tag", BROWSER_IMAGE, "--progress", "plain", str(context)]


def browser_args(name: str, product_id: str, network_of: str | None) -> list[str]:
    """`docker create` for AgnoGuard's own UI crawler. The page's JavaScript runs in here, so it
    gets the same limits as the app: no host folders, no Docker socket, all capabilities dropped,
    memory/CPU/process caps. Files go in and out with `docker cp`."""
    args = [
        "create",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--memory", "1g", "--memory-swap", "1g",
        "--cpus", "1.0",
        "--pids-limit", "512",  # Chromium starts many processes
        "--shm-size", "256m",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--user", "pwuser",
        "--restart", "no",
        "--interactive",  # AI journey steps arrive on stdin
    ]  # fmt: skip
    args += runtime_flags(needs_docker_networking=network_of is not None)
    if network_of:
        args += ["--network", f"container:{network_of}"]
    return [*args, BROWSER_IMAGE, "python", "/tmp/ui_crawler.py", "/tmp/agnoguard-ui.json"]


# Browser Use (the AI browser agent for UI journeys). Its model writes Python that runs next to the
# browser, so everything in this container is treated as untrusted: it gets no host folders, no AI
# key (a one-time run token instead) and a network with only one other machine on it, the gateway.
BROWSER_USE_VERSION = "1.0.8"
PYTHON_BASE = "python:3.12.8-slim@sha256:2199a62885a12290dc9c5be3ca0681d367576ab7bf037da120e564723292a2f0"
BROWSER_USE_IMAGE = f"agnoguard/browser-use:{BROWSER_USE_VERSION}"
BROWSER_USE_DOCKERFILE = (
    f"FROM {PYTHON_BASE}\n"
    "ENV PIP_NO_CACHE_DIR=1 PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers ANONYMIZED_TELEMETRY=false BROWSER_USE_AUTO_LOGIN=false\n"
    f"RUN pip install browser-use=={BROWSER_USE_VERSION} playwright=={PLAYWRIGHT_VERSION} "
    "&& playwright install --with-deps chromium "
    "&& python -c \"import browser_use, playwright.sync_api\" "
    "&& useradd --create-home --uid 10002 agent\n"
)
GATEWAY_PORT, LLM_PORT = 3128, 3129  # the gateway's web proxy and model relay, on the agent's network


def browser_use_build_args(context: Path) -> list[str]:
    return ["build", "--tag", BROWSER_USE_IMAGE, "--progress", "plain", str(context)]


def create_agent_network(name: str, product_id: str) -> None:
    run(["network", "rm", name], timeout=30)
    out = run(["network", "create", "--internal", "--label", f"{LABEL}={product_id}", "--label", f"{INSTANCE_LABEL}={INSTANCE}", name])
    if out.returncode != 0:
        raise DockerError("Couldn't create the agent network")


def gateway_args(name: str, product_id: str) -> list[str]:
    """`docker create` for the gateway: AgnoGuard's own proxy (stdlib Python), the agent's only way out.
    Normal network (it reaches the app and the backend's model relay); joined to the agent's network after."""
    return [
        "create",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--user", "65534:65534",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", "128m", "--memory-swap", "128m",
        "--cpus", "0.5",
        "--pids-limit", "64",
        "--restart", "no",
        "--add-host", "host.docker.internal:host-gateway",
        PYTHON_BASE, "python", "-u", "/tmp/bu_gateway.py", "/tmp/agnoguard-gw.json",
    ]  # fmt: skip


def agent_args(name: str, product_id: str, network: str) -> list[str]:
    """`docker create` for Browser Use: the agent network only (the gateway is all it can reach), non-root,
    no capabilities, no host folders, memory/CPU/process caps."""
    return [
        "create",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--network", network,
        *runtime_flags(needs_docker_networking=True),  # it finds the gateway by name
        "--user", "10002:10002",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", "2g", "--memory-swap", "2g",
        "--cpus", "1.5",
        "--pids-limit", "1024",
        "--shm-size", "512m",
        "--restart", "no",
        "--env", "ANONYMIZED_TELEMETRY=false",
        "--env", "BROWSER_USE_AUTO_LOGIN=false",
        BROWSER_USE_IMAGE, "python", "-u", "/home/agent/bu_agent.py", "/home/agent/agnoguard-bu.json",
    ]  # fmt: skip


# Security scanners (Phase 8). Each runs in its own throwaway container; the product's source is
# copied in with `docker cp` (never mounted) and the report is copied out. Tags are pinned; upgrades
# are deliberate. Scanners that need rule or vulnerability databases get network access; Gitleaks doesn't.
SCANNER_IMAGES = {
    "gitleaks": "zricethezav/gitleaks:v8.21.2",
    "semgrep": "semgrep/semgrep:1.99.0",
    "osv-scanner": "ghcr.io/google/osv-scanner:v1.9.2",
    "trivy": "aquasec/trivy:0.58.1",
    "zap": "ghcr.io/zaproxy/zaproxy:2.15.0",
    "hadolint": "hadolint/hadolint:v2.12.0",  # Dockerfile lint (deployment readiness); prints JSON on stdout
}
# Hosts each network-enabled scanner may reach (HTTPS, port 443), through the egress proxy.
# Anything else is refused. Review when a scanner version changes.
SCANNER_EGRESS = {
    "semgrep": ["semgrep.dev", "*.semgrep.dev"],
    "osv-scanner": ["api.osv.dev", "osv-vulnerabilities.storage.googleapis.com"],
    "trivy": ["ghcr.io", "*.ghcr.io", "pkg-containers.githubusercontent.com", "mirror.gcr.io"],
}
EGRESS_PROXY_PORT = 3128


def egress_proxy_args(name: str, product_id: str) -> list[str]:
    """`docker create` for the egress proxy: normal network (it reaches the internet), joined to the
    scanner's internal network afterwards. Non-root, read-only, no capabilities, small."""
    return [
        "create",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--user", "65534:65534",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--memory", "128m", "--memory-swap", "128m",
        "--cpus", "0.5",
        "--pids-limit", "64",
        "--restart", "no",
        PYTHON_BASE, "python", "-u", "/tmp/egress_proxy.py", "/tmp/egress.json",
    ]  # fmt: skip


def proxy_env(proxy_host: str) -> list[str]:
    """`--env` flags that point a scanner at the proxy."""
    url = f"http://{proxy_host}:{EGRESS_PROXY_PORT}"
    return [arg for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy") for arg in ("--env", f"{key}={url}")]


TRIVY_CACHE_VOLUME ="agnoguard-trivy-cache"  # vulnerability database only; never any product data


def scanner_args(
    name: str,
    product_id: str,
    image: str,
    command: list[str],
    *,
    network: str | None = None,  # "none", or the container whose network to join (ZAP on the sandbox)
    volumes: dict[str, str] | None = None,
    user: str | None = None,
    memory: str = "2g",
    cap_add: tuple[str, ...] = (),
    internal_network: str | None = None,  # an --internal network whose only way out is the egress proxy
    proxy_host: str | None = None,
) -> list[str]:
    """`docker create` for one scanner: no host folders, no Docker socket, all capabilities dropped,
    memory/CPU/process caps. The image's own entrypoint runs `command`."""
    args = [
        "create",
        "--name", name,
        "--label", f"{LABEL}={product_id}",
        "--label", f"{INSTANCE_LABEL}={INSTANCE}",
        "--memory", memory, "--memory-swap", memory,
        "--cpus", "2.0",
        "--pids-limit", "512",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--restart", "no",
    ]  # fmt: skip
    for cap in cap_add:  # only what a tool cannot start without (ZAP, as root, writing its own home folder)
        args += ["--cap-add", cap]
    if user:
        args += ["--user", user]
    if network == "none":
        args += ["--network", "none"]
    elif network:
        args += ["--network", f"container:{network}"]
    elif internal_network and proxy_host:
        args += ["--network", internal_network, *proxy_env(proxy_host)]
    for volume, target in (volumes or {}).items():  # Docker volumes only, never host folders
        args += ["--mount", f"type=volume,source={volume},target={target}"]
    return [*args, image, *command]


def is_running(container: str) -> bool:
    out = run(["inspect", "--format", "{{.State.Running}}", container])
    return out.returncode == 0 and out.stdout.strip() == "true"


def logs(container: str, tail: int = 300) -> str:
    out = run(["logs", "--tail", str(tail), container], timeout=30)
    return (out.stdout or "") + (out.stderr or "")


def remove(container: str | None = None, image: str | None = None) -> None:
    if container:
        run(["rm", "--force", container], timeout=60)
    if image:
        run(["rmi", "--force", image], timeout=60)


def leftover_containers() -> list[str]:
    out = run(["ps", "--all", "--quiet", "--filter", f"label={INSTANCE_LABEL}={INSTANCE}"])
    return [c for c in out.stdout.split() if c]


def leftover_networks() -> list[str]:
    out = run(["network", "ls", "--quiet", "--filter", f"label={INSTANCE_LABEL}={INSTANCE}"])
    return [n for n in out.stdout.split() if n]


def leftover_volumes() -> list[str]:
    out = run(["volume", "ls", "--quiet", "--filter", f"label={INSTANCE_LABEL}={INSTANCE}"])
    return [v for v in out.stdout.split() if v]

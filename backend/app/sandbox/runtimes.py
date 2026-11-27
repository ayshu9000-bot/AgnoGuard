"""Which container runtime runs untrusted code: Docker's default (runc) or gVisor (runsc).

Docker stays the interface; this only decides whether `--runtime runsc` is added. Only containers that
run untrusted code ask (the app, its databases, the UI browser, Browser Use). Scanners and AgnoGuard's
own helpers stay on the default runtime. `docker build` is not covered: it takes no --runtime.

gVisor is one more layer, not complete isolation; the container limits still apply with it.
"""

GVISOR = "runsc"
MODES = ("docker", "auto", "gvisor")


class RuntimeUnavailable(Exception):
    pass


def select(mode: str, installed: set[str], *, needs_docker_networking: bool = False) -> list[str]:
    """`docker run` / `docker create` flags for a container that runs untrusted code.

    docker: always the default runtime.
    auto:   gVisor when installed, except for containers that depend on Docker networking (a shared
            network namespace, or Docker's name lookup): not proven under gVisor's own network stack.
    gvisor: required. Never falls back; an incompatible container fails to run.
    """
    if mode == "docker":
        return []
    if GVISOR not in installed:
        if mode == "gvisor":
            raise RuntimeUnavailable("gVisor is required but not installed")
        return []
    if mode == "auto" and needs_docker_networking:
        return []
    return ["--runtime", GVISOR]

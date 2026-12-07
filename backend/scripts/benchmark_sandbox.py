"""Compare Docker's default runtime with gVisor (runsc) on this machine.

    python scripts/benchmark_sandbox.py [--runs 3] [--out results.json]

Standard library only; reads no AgnoGuard settings or data. Every container runs with no network, no
capabilities and memory/process limits, and is removed afterwards. Needs the images already pulled
(a normal AgnoGuard security run pulls the scanner images). The scanners read a copy of backend/app.

Times include container start. Memory and CPU are the highest `docker stats` samples: workloads that
finish between samples show "-". gVisor is measured only where the Docker engine offers `runsc`.
"""

import argparse
import json
import shutil
import statistics
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

SOURCE = Path(__file__).resolve().parent.parent / "app"
PYTHON = "python:3.12.8-slim"
RULES = "rules:\n- id: bench-eval\n  languages: [python]\n  severity: WARNING\n  message: eval\n  pattern: eval(...)\n"


def py(code: str) -> list[str]:
    return ["python", "-c", code]


# name -> (image, command, needs the source copied in, exit codes that mean "ran")
WORKLOADS = {
    "startup": (PYTHON, py("pass"), False, {0}),
    "cpu": (PYTHON, py("import hashlib\nd=b'x'\nfor _ in range(3_000_000): d=hashlib.sha256(d).digest()"), False, {0}),
    "memory": (PYTHON, py("import time\nb=bytearray(400*1024*1024)\nfor i in range(0,len(b),4096): b[i]=1\ntime.sleep(3)"), False, {0}),
    "file-io": (PYTHON, py("import os\nos.mkdir('/tmp/f')\nfor i in range(20000): open(f'/tmp/f/{i}','wb').write(os.urandom(4096))\nfor i in range(20000): open(f'/tmp/f/{i}','rb').read()"), False, {0}),
    "build (compile stdlib)": (PYTHON, ["python", "-m", "compileall", "-q", "-f", "/usr/local/lib/python3.12"], False, {0}),
    "gitleaks": ("zricethezav/gitleaks:v8.21.2", ["detect", "--no-git", "--source", "/src", "--no-banner"], True, {0, 1}),
    "semgrep": ("semgrep/semgrep:1.99.0", ["semgrep", "scan", "--config", "/rules.yml", "--metrics=off", "--disable-version-check", "/src"], True, {0}),
}


def docker(*args: str, timeout: float = 900) -> subprocess.CompletedProcess[str]:
    return subprocess.run([DOCKER, *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout)


def find_docker() -> str:
    found = shutil.which("docker") or r"C:\Program Files\Docker\Docker\resources\bin\docker.exe"
    if not Path(found).exists():
        raise SystemExit("Docker not found")
    return found


def megabytes(text: str) -> float:
    for unit, factor in (("GiB", 1024), ("MiB", 1), ("KiB", 1 / 1024), ("B", 1 / 1024 / 1024)):
        if text.endswith(unit):
            return float(text[: -len(unit)]) * factor
    return 0.0


def one_run(runtime: str, name: str, staged: Path) -> dict:
    image, command, needs_source, ok = WORKLOADS[name]
    container = f"agnoguard-bench-{uuid.uuid4().hex[:10]}"
    create = [
        "create", "--name", container, "--runtime", runtime, "--network", "none",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--memory", "2g", "--memory-swap", "2g", "--cpus", "2.0", "--pids-limit", "512",
        image, *command,
    ]  # fmt: skip
    try:
        made = docker(*create)
        if made.returncode != 0:
            return {"error": made.stderr.strip()[-300:]}
        if needs_source:
            for src, dest in ((staged / "src", "/src"), (staged / "rules.yml", "/rules.yml")):
                if docker("cp", str(src), f"{container}:{dest}").returncode != 0:
                    return {"error": "docker cp failed"}
        peak_mb = peak_cpu = None
        started = time.perf_counter()
        proc = subprocess.Popen([DOCKER, "start", "--attach", container], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        finished: float | None = None
        while finished is None:
            if name != "startup":
                sample = docker("stats", "--no-stream", "--format", "{{.CPUPerc}}|{{.MemUsage}}", container, timeout=30)
                cpu, _, memory = sample.stdout.strip().partition("|")
                used = megabytes(memory.split(" / ")[0]) if memory else 0.0
                if used > 0:
                    peak_mb = max(peak_mb or 0.0, used)
                    peak_cpu = max(peak_cpu or 0.0, float(cpu.rstrip("%") or 0))
            try:
                proc.wait(timeout=0.1)
                finished = time.perf_counter()
            except subprocess.TimeoutExpired:
                if time.perf_counter() - started > 900:
                    proc.kill()
                    return {"error": "took longer than 900 s"}
        # Docker's own clock: unaffected by how long a stats sample takes.
        state = docker("inspect", "--format", "{{.State.ExitCode}}|{{.State.StartedAt}}|{{.State.FinishedAt}}", container)
        code, begun, ended = state.stdout.strip().split("|")
        if int(code) not in ok:
            logs = docker("logs", "--tail", "5", container)
            return {"error": f"exit {code}: {(logs.stderr or logs.stdout).strip()[-300:]}"}
        wall = finished - started
        inside = seconds_between(begun, ended)
        return {"seconds": wall if name == "startup" else inside, "peak_mb": peak_mb, "peak_cpu": peak_cpu}
    finally:
        docker("rm", "--force", container, timeout=120)


def seconds_between(begun: str, ended: str) -> float:
    def parse(stamp: str) -> float:  # e.g. 2026-01-01T10:00:00.123456789Z
        whole, _, fraction = stamp.rstrip("Z").partition(".")
        return time.mktime(time.strptime(whole, "%Y-%m-%dT%H:%M:%S")) + float(f"0.{fraction or 0}")

    return parse(ended) - parse(begun)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--out", type=Path)
    options = parser.parse_args()

    global DOCKER
    DOCKER = find_docker()
    info = docker("info", "--format", "{{json .Runtimes}}", timeout=30)
    if info.returncode != 0:
        raise SystemExit("Docker is not running")
    available = json.loads(info.stdout)
    chosen = [r for r in ("runc", "runsc") if r in available]
    if "runsc" not in chosen:
        print("gVisor (runsc) is not installed in this Docker engine: measuring runc only.\n")

    results: dict[str, dict[str, dict]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        staged = Path(tmp)
        shutil.copytree(SOURCE, staged / "src", ignore=shutil.ignore_patterns("__pycache__", ".env", "*.key"))
        (staged / "rules.yml").write_text(RULES, encoding="utf-8")
        for name, (image, *_) in WORKLOADS.items():
            if docker("image", "inspect", image, timeout=30).returncode != 0:
                print(f"{name}: image {image} not pulled, skipped")
                continue
            for runtime in chosen:
                runs = [one_run(runtime, name, staged) for _ in range(max(1, options.runs))]
                good = [r for r in runs if "seconds" in r]
                if not good:
                    results.setdefault(name, {})[runtime] = {"error": runs[-1]["error"]}
                    print(f"{name} [{runtime}]: {runs[-1]['error']}", flush=True)
                    continue
                memory = [r["peak_mb"] for r in good if r["peak_mb"] is not None]
                cpu = [r["peak_cpu"] for r in good if r["peak_cpu"] is not None]
                row = {
                    "seconds": round(statistics.median(r["seconds"] for r in good), 2),
                    "peak_mb": round(max(memory)) if memory else None,
                    "peak_cpu": round(max(cpu)) if cpu else None,
                    "runs": len(good),
                }
                results.setdefault(name, {})[runtime] = row
                print(f"{name} [{runtime}]: {row}", flush=True)

    print("\n| Workload | Runtime | Median s | Peak MB | Peak CPU % |\n|---|---|---|---|---|")
    for name, by_runtime in results.items():
        for runtime, row in by_runtime.items():
            cells = [row.get(k) for k in ("seconds", "peak_mb", "peak_cpu")]
            print(f"| {name} | {runtime} | " + " | ".join("-" if c is None else str(c) for c in cells) + " |")
    if options.out:
        options.out.write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()

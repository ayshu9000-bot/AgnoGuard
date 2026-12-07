"""Deployment readiness: is this app ready to be deployed and operated?

Two kinds of evidence, both reported honestly:
- From the running app (sandbox or an authorised non-production Live URL): does it answer, and does
  it have a health endpoint an orchestrator or load balancer can use? Read-only GET requests.
- From the source: a Dockerfile (linted with Hadolint in a throwaway container), .dockerignore,
  pinned dependencies, documented environment variables, CI, tests and a README.

What it does not do: deploy anything, or prove the app will survive production traffic. A gap is a
"failed" result with a low or medium severity and a plain next step. A check that couldn't run is
"skipped", "blocked" or "error", never "passed".
"""

import re
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field, field_validator

from ... import workspace
from ...sandbox import docker
from .. import evidence
from . import security_parsers as P
from .base import AdapterOutcome, ResultData, RunContext
from .security_adapter import Scan, _artifacts, _run_scan

TOOL = "deployment"
TOOL_VERSION = "bundle-1"
HEALTH_PATHS = ("/health", "/healthz", "/health/live", "/health/ready", "/ready", "/readyz", "/livez", "/status", "/api/health", "/actuator/health", "/_health")
HEALTHY_WORDS = ("ok", "up", "healthy", "ready", "alive", "pass", "running")


class DeploymentOptions(BaseModel):
    health_paths: list[str] = Field(default_factory=list, max_length=5, alias="healthPaths")  # tried first
    dockerfile_lint: bool = Field(True, alias="dockerfileLint")
    request_timeout: float = Field(8, ge=1, le=30, alias="requestTimeout")

    model_config = {"populate_by_name": True}

    @field_validator("health_paths")
    @classmethod
    def valid_paths(cls, values: list[str]) -> list[str]:
        out = []
        for v in values:
            v = v.strip()
            if not v.startswith("/") or v.startswith("//") or len(v) > 200 or any(c.isspace() for c in v):
                raise ValueError(f"Use paths like /health, not full URLs: {v[:60]}")
            out.append(v)
        return out

    def needs_approval(self) -> bool:
        return False  # GET requests and a lint; nothing changes


class DeploymentAdapter:
    capability = "deployment"
    tool = TOOL

    def version(self) -> str:
        return TOOL_VERSION

    def run(self, ctx: RunContext) -> AdapterOutcome:
        outcome = lambda status, detail=None, **kw: AdapterOutcome(status=status, tool=TOOL, tool_version=TOOL_VERSION, detail=detail, **kw)  # noqa: E731
        if ctx.discovery.get("applicationType") in ("mobile-app", "mobile-artifact"):
            root = ctx.product_root
            if not (root and root.is_dir()):
                return outcome("completed", None, results=[ResultData("Mobile readiness", "blocked", description="No mobile source or package found.")])
            if ctx.discovery.get("applicationType") == "mobile-artifact":
                return outcome("completed", None, results=[mobile_package_signing(root)])
            return outcome("completed", None, results=mobile_source_readiness(root))

        opts = DeploymentOptions.model_validate(ctx.options)
        hidden = [s for s in ctx.secrets + list(ctx.headers.values()) if s]
        results: list[ResultData] = []

        # ── Running app ─────────────────────────────────────────────────────
        base = ctx.target_url.strip().rstrip("/")
        if not base or not base.startswith(("http://", "https://")):
            results.append(ResultData("Target reachability", "skipped", code="DEP-URL", description="No Live URL or running sandbox URL was provided; running static deployment readiness checks only."))
        else:
            ctx.progress("Checking the running app")
            started = time.monotonic()
            home = _get(base + "/", ctx.headers, opts.request_timeout)
            if isinstance(home, str):
                return outcome("blocked", "Target unreachable", results=[ResultData("Target reachability", "blocked", description=f"No response from {ctx.target_url}")])
            if ctx.target_kind == "sandbox":
                results.append(ResultData("App builds and starts", "passed", code="DEP-START", description="AgnoGuard built the app and started it in the sandbox, and it answers requests."))
            else:
                results.append(ResultData("App builds and starts", "skipped", code="DEP-START", description="A Live URL was tested, so the build and start from source weren't checked."))
            results.append(_home_result(home, ctx.target_url, int((time.monotonic() - started) * 1000)))
            results.append(_health_result(base, opts, ctx.headers))

        # ── Source ──────────────────────────────────────────────────────────
        if ctx.product_root is None or not ctx.product_root.is_dir():
            results.append(ResultData("Source checks", "blocked", code="DEP-SRC", description="There is no source code to check."))
            return self._finish(ctx, results, [], hidden, outcome)
        ceiling = workspace.product_dir(ctx.product_id) if ctx.product_id else ctx.product_root
        results += source_results(ctx.product_root, ceiling, ctx.discovery)

        # ── Dockerfile lint ─────────────────────────────────────────────────
        runs = []
        dockerfiles = [c for c in (ctx.discovery.get("containerFiles") or []) if Path(c).name == "Dockerfile"][:3]
        if opts.dockerfile_lint and dockerfiles:
            ctx.progress("Checking the Dockerfile")
            ok, why = docker.status()
            if not ok:
                results.append(ResultData("Dockerfile lint", "skipped", code="DEP-LINT", description=f"The Dockerfile linter runs in Docker. {why}. Nothing was linted."))
            else:
                scan = Scan("hadolint", "Dockerfile", ["/bin/hadolint", "--format", "json", *[f"/src/{c}" for c in dockerfiles]], "-", P.parse_hadolint, network="none")
                run = _run_scan(ctx, scan, time.monotonic() + 300)
                runs.append(run)
                results += lint_results(run)
        return self._finish(ctx, results, runs, hidden, outcome)

    def _finish(self, ctx: RunContext, results: list[ResultData], runs: list[Any], hidden: list[str], outcome: Any) -> AdapterOutcome:
        artifacts = _artifacts(ctx, runs, hidden)
        artifacts.append(evidence.store_text(ctx.run_id, "deployment-checks.json", _as_json(results), "report", "Deployment checks", secrets=hidden))
        summary = {
            "failed": sum(r.status == "failed" for r in results),
            "passed": sum(r.status == "passed" for r in results),
            "skipped": sum(r.status in ("skipped", "inconclusive") for r in results),
            "errors": sum(r.status in ("error", "blocked") for r in results),
            "high": sum(r.status == "failed" and r.severity == "high" for r in results),
            "medium": sum(r.status == "failed" and r.severity == "medium" for r in results),
            "low": sum(r.status == "failed" and r.severity == "low" for r in results),
        }
        return outcome("completed", None, results=results, summary=summary, artifacts=artifacts)


def _as_json(results: list[ResultData]) -> str:
    import json

    return json.dumps([{"name": r.name, "status": r.status, "severity": r.severity, "code": r.code, "description": r.description, "actual": r.actual} for r in results], indent=1)


# ── Running app ──────────────────────────────────────────────────────────────
def _get(url: str, headers: dict[str, str], timeout: float) -> httpx.Response | str:
    try:
        return httpx.get(url, headers=headers, timeout=timeout, follow_redirects=False)
    except httpx.HTTPError as exc:
        return type(exc).__name__


def _home_result(resp: httpx.Response, url: str, ms: int) -> ResultData:
    if resp.status_code >= 500:
        return ResultData("App answers requests", "failed", "high", "DEP-RUN", f"The home page returned HTTP {resp.status_code}.", actual=f"HTTP {resp.status_code} in {ms} ms", expected="HTTP status below 500")
    return ResultData("App answers requests", "passed", code="DEP-RUN", description=f"The home page returned HTTP {resp.status_code} in {ms} ms.")


def _health_result(base: str, opts: DeploymentOptions, headers: dict[str, str]) -> ResultData:
    tried = []
    for path in [*opts.health_paths, *[p for p in HEALTH_PATHS if p not in opts.health_paths]]:
        resp = _get(base + path, headers, opts.request_timeout)
        tried.append(path)
        if isinstance(resp, str) or resp.status_code != 200:
            continue
        body = resp.text[:300].lower()
        ctype = resp.headers.get("content-type", "")
        # A catch-all page that answers 200 for any path (single-page apps) is not a health endpoint.
        if "text/html" in ctype and not any(w in body for w in HEALTHY_WORDS):
            continue
        return ResultData("Health endpoint", "passed", code="DEP-HEALTH", description=f"{path} answers 200, so a load balancer or Kubernetes can tell the app is alive.", actual=f"GET {path} -> 200")
    return ResultData(
        "Health endpoint", "failed", "medium", "DEP-HEALTH",
        "No health endpoint was found. Load balancers and Kubernetes use one to know when to send traffic and when to restart the app.",
        expected="A path such as /health that answers 200 while the app is working", actual="Tried: " + ", ".join(tried),
        reproduction="curl -i " + base + "/health",
    )  # fmt: skip


# ── Source ───────────────────────────────────────────────────────────────────
def _exists(roots: list[Path], *patterns: str) -> str | None:
    for root in roots:
        for pat in patterns:
            for hit in root.glob(pat):
                if hit.exists():
                    return hit.relative_to(root).as_posix() if root.is_dir() else hit.name
    return None


def _roots(product_root: Path, ceiling: Path) -> list[Path]:
    """The source folder and its parents up to the product's own workspace (never above it)."""
    roots = [product_root]
    try:
        ceiling = ceiling.resolve()
        cur = product_root.resolve()
        while cur != ceiling and ceiling in cur.parents:
            cur = cur.parent
            roots.append(cur)
    except OSError:
        pass
    return roots


def _pinned_ratio(req: Path) -> tuple[int, int]:
    lines = [ln.split("#")[0].strip() for ln in req.read_text(encoding="utf-8", errors="replace").splitlines()]
    deps = [ln for ln in lines if ln and not ln.startswith(("-", "git+", "http"))]
    return sum(1 for d in deps if re.search(r"==|@\s*\S", d)), len(deps)


def source_results(root: Path, ceiling: Path, discovery: dict[str, Any]) -> list[ResultData]:
    roots = _roots(root, ceiling)
    out: list[ResultData] = []

    def gap(name: str, code: str, severity: str, text: str, fix: str) -> None:
        out.append(ResultData(name, "failed", severity, code, text, expected=fix))

    def ok(name: str, code: str, text: str) -> None:
        out.append(ResultData(name, "passed", code=code, description=text))

    def skip(name: str, code: str, text: str) -> None:
        out.append(ResultData(name, "skipped", code=code, description=text))

    container = discovery.get("containerFiles") or []
    has_dockerfile = any(Path(c).name == "Dockerfile" for c in container)
    if has_dockerfile:
        ok("Dockerfile", "DEP-DOCKERFILE", "The source has a Dockerfile.")
        if _exists(roots, ".dockerignore", "*/.dockerignore"):
            ok(".dockerignore", "DEP-DOCKERIGNORE", "A .dockerignore keeps .git, node_modules and local files out of the image.")
        else:
            gap(".dockerignore", "DEP-DOCKERIGNORE", "low", "No .dockerignore, so the image build copies everything: .git, node_modules, local .env files.", "Add a .dockerignore listing .git, node_modules, .env and test data.")
    else:
        gap("Dockerfile", "DEP-DOCKERFILE", "medium", "The source has no Dockerfile. AgnoGuard generated one for the sandbox, but that isn't yours to deploy.", "Add a Dockerfile (or another documented way to build and run the app).")
        skip(".dockerignore", "DEP-DOCKERIGNORE", "No Dockerfile, so nothing to check.")

    managers = set(discovery.get("packageManagers") or [])
    locks = {"npm": ("package-lock.json", "npm-shrinkwrap.json"), "yarn": ("yarn.lock",), "pnpm": ("pnpm-lock.yaml",), "composer": ("composer.lock",), "go": ("go.sum",), "bundler": ("Gemfile.lock",)}
    checked = False
    for mgr, names in locks.items():
        if mgr in managers or (mgr == "npm" and "node" in {m.lower() for m in managers}):
            checked = True
            found = _exists(roots, *names, *[f"*/{n}" for n in names])
            if found:
                ok(f"Pinned dependencies ({mgr})", "DEP-LOCK", f"{found} fixes the exact package versions, so the deployed app matches what was tested.")
            elif mgr in ("yarn", "pnpm") and _exists(roots, "package-lock.json", "*/package-lock.json"):
                continue
            else:
                gap(f"Pinned dependencies ({mgr})", "DEP-LOCK", "low", f"No lock file ({names[0]}): each build can install different package versions.", f"Commit {names[0]}.")
    if managers & {"pip", "poetry", "pipenv"} or discovery.get("dependencyCounts", {}).get("python"):
        checked = True
        lock = _exists(roots, "poetry.lock", "Pipfile.lock", "uv.lock", "pdm.lock", "*/poetry.lock", "*/uv.lock")
        req = next(iter(sorted(root.glob("requirements*.txt"))), None) or next(iter(sorted(root.glob("*/requirements*.txt"))), None)
        if lock:
            ok("Pinned dependencies (python)", "DEP-LOCK", f"{lock} fixes the exact package versions.")
        elif req is not None:
            pinned, total = _pinned_ratio(req)
            if total and pinned / total >= 0.8:
                ok("Pinned dependencies (python)", "DEP-LOCK", f"{pinned} of {total} packages in {req.name} have exact versions.")
            else:
                gap("Pinned dependencies (python)", "DEP-LOCK", "low", f"Only {pinned} of {total} packages in {req.name} have exact versions (==), so builds can differ over time.", "Pin versions (pip freeze, pip-compile or a lock file).")
        else:
            gap("Pinned dependencies (python)", "DEP-LOCK", "low", "No requirements file or lock file was found.", "Add requirements.txt with exact versions, or a lock file.")
    if not checked:
        skip("Pinned dependencies", "DEP-LOCK", "No supported package manager was found, so this wasn't checked.")

    env_vars = discovery.get("envVars") or []
    example = _exists(roots, ".env.example", ".env.sample", ".env.template", "env.example", ".env.dist", "*/.env.example")
    if example:
        ok("Environment variables documented", "DEP-ENV", f"{example} lists the settings the app needs.")
    elif env_vars:
        gap("Environment variables documented", "DEP-ENV", "low", f"The code reads {len(env_vars)} environment variable(s) ({', '.join(env_vars[:6])}{'…' if len(env_vars) > 6 else ''}) but no .env.example lists them.", "Add a .env.example with every variable and a safe placeholder value.")
    else:
        skip("Environment variables documented", "DEP-ENV", "The code reads no environment variables that AgnoGuard could detect.")

    if _exists(roots, ".github/workflows/*.yml", ".github/workflows/*.yaml", ".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml", ".circleci/config.yml", "bitbucket-pipelines.yml", ".travis.yml"):
        ok("Continuous integration", "DEP-CI", "A CI pipeline is configured.")
    else:
        gap("Continuous integration", "DEP-CI", "low", "No CI pipeline was found, so nothing builds and tests every change before it ships.", "Add a pipeline (GitHub Actions, GitLab CI, …) that builds and runs the tests.")

    if discovery.get("testConfigs") or _exists(roots, "tests", "test", "__tests__", "*/tests", "*/__tests__", "spec"):
        ok("Automated tests", "DEP-TESTS", "The source contains automated tests.")
    else:
        gap("Automated tests", "DEP-TESTS", "low", "No automated tests were found.", "Add tests for the main flows, and run them in CI.")

    if _exists(roots, "README*", "readme*", "docs/README*"):
        ok("README", "DEP-README", "A README is present.")
    else:
        gap("README", "DEP-README", "low", "No README: nobody else knows how to build, configure or run the app.", "Add a README with how to run, configure and deploy it.")
    return out


def lint_results(run: Any) -> list[ResultData]:
    if run.status in ("error", "blocked"):
        return [ResultData("Dockerfile lint", run.status, code="DEP-LINT", description="The Dockerfile linter couldn't run, so the Dockerfile wasn't checked. This is not a pass.", error=run.detail or None)]
    if run.status != "ok":
        return [ResultData("Dockerfile lint", "skipped", code="DEP-LINT", description=run.detail or "Not run.")]
    listed = [f for f in sorted(run.findings, key=P.rank) if f.severity != "info"]
    if not listed:
        return [ResultData("Dockerfile lint", "passed", code="DEP-LINT", description="Hadolint found no problems in the Dockerfile.")]
    return [ResultData(f"Dockerfile: {f.title}"[:200], "failed", f.severity, f.rule, f"{f.rule} · Hadolint", expected=f.fix or None, actual=f.location) for f in listed[:50]]


# ── Mobile ───────────────────────────────────────────────────────────────────
_APK_SIG_BLOCK = b"APK Sig Block 42"  # v2/v3 signatures sit in this block, not in META-INF
_JAR_SIGNATURE = ("*.RSA", "*.DSA", "*.EC")
_SKIP_MOBILE = {"node_modules", ".git", "build", ".gradle", "Pods"}


def _has_jar_signature(root: Path) -> bool:
    meta = root / "META-INF"
    return meta.is_dir() and any(next(meta.glob(p), None) for p in _JAR_SIGNATURE)


def _has_apk_signing_block(apk: Path) -> bool:
    """Stream the file: the block can be anywhere before the central directory."""
    tail = b""
    with open(apk, "rb") as fh:
        while chunk := fh.read(1024 * 1024):
            if _APK_SIG_BLOCK in tail + chunk:
                return True
            tail = chunk[-len(_APK_SIG_BLOCK) :]
    return False


def mobile_package_signing(root: Path) -> ResultData:
    """Is the uploaded .apk / .aab / .ipa signed? `root` is the unpacked package."""
    if (root / "Payload").is_dir():
        apps = [a for a in (root / "Payload").glob("*.app") if a.is_dir()]
        signed = bool(apps) and all((a / "_CodeSignature" / "CodeResources").is_file() for a in apps)
        profile = any((a / "embedded.mobileprovision").is_file() for a in apps)
        how = "code signature" + (" and provisioning profile" if profile else ", no provisioning profile")
        return ResultData("Mobile package signing", "passed" if signed else "failed", severity=None if signed else "high", code="DEP-MOBILE-SIGN",
                          description=f"iOS app has a {how}." if signed else "The iOS app has no code signature (_CodeSignature/CodeResources), so it can't be installed or released.")  # fmt: skip
    if (root / "BundleConfig.pb").is_file():
        signed = _has_jar_signature(root)
        return ResultData("Mobile package signing", "passed" if signed else "failed", severity=None if signed else "high", code="DEP-MOBILE-SIGN",
                          description="App bundle is signed (META-INF)." if signed else "The app bundle is not signed; Google Play rejects unsigned bundles.")  # fmt: skip
    apk = root.parent / "artifact.apk"
    v1 = _has_jar_signature(root)
    v2 = apk.is_file() and _has_apk_signing_block(apk)
    schemes = ", ".join(s for s, ok in (("v1 (JAR)", v1), ("v2/v3 (APK Signature Scheme)", v2)) if ok)
    signed = v1 or v2
    return ResultData("Mobile package signing", "passed" if signed else "failed", severity=None if signed else "high", code="DEP-MOBILE-SIGN",
                      description=f"APK is signed: {schemes}." if signed else "The APK has no v1 or v2/v3 signature, so Android won't install it.")  # fmt: skip


def _mobile_files(root: Path, pattern: str) -> list[Path]:
    return [p for p in root.rglob(pattern) if p.is_file() and not _SKIP_MOBILE & set(p.relative_to(root).parts)][:20]


def mobile_source_readiness(root: Path) -> list[ResultData]:
    """Build and release setup of a mobile source repository."""
    results: list[ResultData] = []
    gradle = _mobile_files(root, "build.gradle*")
    pubspec = (root / "pubspec.yaml").is_file()
    xcode = any(p.suffix in (".xcodeproj", ".xcworkspace") for p in root.rglob("*.xc*") if not _SKIP_MOBILE & set(p.relative_to(root).parts))
    rn = (root / "package.json").is_file() and any(k in (root / "package.json").read_text(encoding="utf-8", errors="ignore") for k in ('"react-native"', '"expo"'))
    found = [n for n, ok in (("Gradle", bool(gradle)), ("Flutter", pubspec), ("Xcode", xcode), ("React Native/Expo", rn)) if ok]
    results.append(ResultData("Mobile build configuration", "passed" if found else "failed", severity=None if found else "medium", code="DEP-MOBILE-BUILD",
                              description=f"Build setup found: {', '.join(found)}." if found else "No Gradle, Flutter, Xcode or React Native build setup was found."))  # fmt: skip
    if gradle:
        text = "\n".join(g.read_text(encoding="utf-8", errors="ignore") for g in gradle)
        release_signing = re.search(r"signingConfigs\s*\{[^}]*\brelease\b", text, re.S) is not None
        results.append(ResultData("Android release signing", "passed" if release_signing else "failed", severity=None if release_signing else "low", code="DEP-MOBILE-RELEASE-SIGN",
                                  description="A release signingConfig is defined in Gradle." if release_signing else "No release signingConfig in Gradle: release builds need signing set up (or Play App Signing)."))  # fmt: skip
        versioned = re.search(r"versionCode", text) is not None
        results.append(ResultData("Android version code", "passed" if versioned or pubspec else "failed", severity=None if versioned or pubspec else "low", code="DEP-MOBILE-VERSION",
                                  description="The app version is set." if versioned or pubspec else "No versionCode in Gradle; each release needs a higher versionCode."))  # fmt: skip
    return results

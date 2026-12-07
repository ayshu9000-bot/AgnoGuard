"""Static product discovery.

Reads files only — nothing is installed, built or executed. Detects languages,
frameworks, dependencies, likely start commands, API specs and test configs.
"""

import json
import fnmatch
import os
import re
import sys
import tomllib
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from ..config import settings

SKIP_DIRS = frozenset(settings.exclude_dirs)  # AGNOGUARD_EXCLUDE_DIRS
MAX_SCAN_FILES = 50_000
MAX_READ_BYTES = 2 * 1024 * 1024

LANGUAGES = {
    ".py": "Python", ".js": "JavaScript", ".jsx": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript",
    ".ts": "TypeScript", ".tsx": "TypeScript", ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rb": "Ruby",
    ".php": "PHP", ".cs": "C#", ".rs": "Rust", ".swift": "Swift", ".scala": "Scala", ".c": "C", ".h": "C",
    ".cpp": "C++", ".hpp": "C++", ".vue": "Vue", ".svelte": "Svelte", ".html": "HTML", ".css": "CSS",
    ".scss": "CSS", ".dart": "Dart",
}

NPM_FRAMEWORKS = {
    "react": ("React", "frontend"), "next": ("Next.js", "fullstack"), "vue": ("Vue", "frontend"),
    "nuxt": ("Nuxt", "fullstack"), "@angular/core": ("Angular", "frontend"), "svelte": ("Svelte", "frontend"),
    "@sveltejs/kit": ("SvelteKit", "fullstack"), "vite": ("Vite", "tooling"), "express": ("Express", "backend"),
    "@nestjs/core": ("NestJS", "backend"), "fastify": ("Fastify", "backend"), "koa": ("Koa", "backend"),
    "@remix-run/react": ("Remix", "fullstack"),
    "react-native": ("React Native", "mobile"), "expo": ("Expo", "mobile"),
    "@capacitor/core": ("Capacitor", "mobile"), "@ionic/react": ("Ionic", "frontend"),
    "@ionic/vue": ("Ionic", "frontend"), "@ionic/angular": ("Ionic", "frontend"),
}
PY_FRAMEWORKS = {
    "fastapi": ("FastAPI", "backend"), "flask": ("Flask", "backend"), "django": ("Django", "backend"),
    "starlette": ("Starlette", "backend"), "aiohttp": ("aiohttp", "backend"), "tornado": ("Tornado", "backend"),
    "streamlit": ("Streamlit", "frontend"),
}
TEST_FILES = {
    "playwright.config": "Playwright", "cypress.config": "Cypress", "jest.config": "Jest",
    "vitest.config": "Vitest", "pytest.ini": "pytest", "conftest.py": "pytest", "locustfile.py": "Locust",
    "karma.conf": "Karma", "phpunit.xml": "PHPUnit",
}
SPEC_NAME = re.compile(r"(openapi|swagger)[^/]*\.(json|ya?ml)$", re.I)
_IMPORT = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import|import\s+([A-Za-z_][\w.]*))", re.M)
# GUI toolkits: a program that opens a window on the desktop, not a web server.
DESKTOP_GUI = {
    "tkinter": "Tkinter", "PyQt5": "PyQt", "PyQt6": "PyQt", "PySide6": "PySide", "PySide2": "PySide",
    "pygame": "Pygame", "kivy": "Kivy", "wx": "wxPython", "customtkinter": "CustomTkinter",
}


def _read_text(path: Path) -> str | None:
    try:
        if path.stat().st_size > MAX_READ_BYTES:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _python_requirements(root: Path, files: list[Path]) -> set[str]:
    names: set[str] = set()
    for f in files:
        if f.name.lower().startswith("requirements") and f.suffix == ".txt":
            for line in (_read_text(f) or "").splitlines():
                line = line.split("#")[0].strip()
                if line and not line.startswith("-"):
                    names.add(re.split(r"[<>=!~\[; ]", line, maxsplit=1)[0].lower())
        elif f.name == "pyproject.toml":
            try:
                data = tomllib.loads(_read_text(f) or "")
            except tomllib.TOMLDecodeError:
                continue
            deps = list(data.get("project", {}).get("dependencies", []))
            poetry = data.get("tool", {}).get("poetry", {}).get("dependencies", {})
            deps += list(poetry.keys()) if isinstance(poetry, dict) else []
            for d in deps:
                names.add(re.split(r"[<>=!~\[; ]", str(d), maxsplit=1)[0].lower())
    names.discard("")
    return names


def _spec_info(path: Path) -> dict[str, Any] | None:
    text = _read_text(path)
    if not text:
        return None
    try:
        doc = json.loads(text) if path.suffix == ".json" else yaml.safe_load(text)
    except (json.JSONDecodeError, yaml.YAMLError):
        return None
    if not isinstance(doc, dict):
        return None
    if "openapi" in doc:
        fmt = f"OpenAPI {doc['openapi']}"
    elif "swagger" in doc:
        fmt = f"Swagger {doc['swagger']}"
    else:
        return None
    paths = doc.get("paths") if isinstance(doc.get("paths"), dict) else {}
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    return {"format": fmt, "title": str(info.get("title", ""))[:120], "operations": sum(
        1 for p in paths.values() if isinstance(p, dict) for m in p if m.lower() in {"get", "post", "put", "patch", "delete"}
    )}


_ENV_READ = re.compile(
    r"""(?:os\.getenv|os\.environ\.get|os\.Getenv|os\.LookupEnv|getenv|env|config|System\.getenv|Environment\.GetEnvironmentVariable)\(\s*['"]([A-Z][A-Z0-9_]{1,63})['"]"""
    r"""|os\.environ\[\s*['"]([A-Z][A-Z0-9_]{1,63})['"]\s*\]"""
    r"""|(?:process|import\.meta)\.env\.([A-Z][A-Z0-9_]{1,63})"""
    r"""|(?:process|import\.meta)\.env\[\s*['"]([A-Z][A-Z0-9_]{1,63})['"]\s*\]"""
    r"""|\$_(?:ENV|SERVER)\[\s*['"]([A-Z][A-Z0-9_]{1,63})['"]\s*\]"""
    r"""|ENV(?:\.fetch\(\s*|\[\s*)['"]([A-Z][A-Z0-9_]{1,63})['"]"""
    r"""|(?:std::)?env::var\(\s*['"]([A-Z][A-Z0-9_]{1,63})['"]\s*\)"""
    r"""|option_env!\(\s*['"]([A-Z][A-Z0-9_]{1,63})['"]\s*\)"""
    r"""|\$\{\s*([A-Z][A-Z0-9_]{1,63})(?::[-=?+][^}]*)?\s*\}"""
)
_ENV_FILE = re.compile(r"^\s*(?:export\s+|ENV\s+)?([A-Z][A-Z0-9_]{1,63})\s*(?:=|:|\s)", re.M)
_KEY_LIKE_PATTERN = re.compile(
    r"""\b([A-Z][A-Z0-9_]{1,50}_(?:API_KEY|KEY|SECRET|TOKEN|PASSWORD|PASS|PWD|AUTH|CREDENTIAL|CREDENTIALS|PRIVATE_KEY|PUBLIC_KEY|ACCESS_KEY|CLIENT_ID|CLIENT_SECRET|DATABASE_URL|REDIS_URL|DSN|WEBHOOK|SIGNING_KEY|ENCRYPTION_KEY|BEARER|OAUTH))\b"""
)
_BINARY_EXTS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".svg", ".woff", ".woff2", ".ttf", ".eot",
    ".pdf", ".zip", ".tar", ".gz", ".bz2", ".7z", ".exe", ".dll", ".so", ".dylib", ".apk", ".aab",
    ".ipa", ".jar", ".class", ".pyc", ".pyo", ".wasm", ".mp3", ".mp4", ".mov", ".avi", ".db", ".sqlite",
}
# Variables every runtime sets: not worth suggesting.
_ENV_IGNORE = {
    "PATH", "HOME", "PORT", "HOST", "NODE_ENV", "PWD", "USER", "TERM", "LANG", "TZ", "DEBUG",
    "HOSTNAME", "SHELL", "TMPDIR", "CI", "PUBLIC_KEY", "PRIMARY_KEY", "FOREIGN_KEY", "SORT_KEY",
}


def _is_env_or_dockerfile(f: Path) -> bool:
    name = f.name.lower()
    return name.startswith(".env") or name.endswith(".env") or name in ("env.example", "env.sample", "env.template") or name.startswith("dockerfile")


def _is_sensitive_filename(path: Path) -> bool:
    """Classify likely secret files by basename only; never inspect their contents."""
    name = path.name.lower()
    if any(fnmatch.fnmatch(name, pattern.lower()) for pattern in settings.secret_file_ignore):
        return False
    return any(fnmatch.fnmatch(name, pattern.lower()) for pattern in settings.secret_file_patterns)


def _env_vars(files: list[Path]) -> list[str]:
    """Scan all text files in the uploaded source or git repo to dynamically discover API keys, secrets, and env vars."""
    found: set[str] = set()
    for f in files:
        if f.suffix.lower() in _BINARY_EXTS or _is_sensitive_filename(f):
            continue
        text = _read_text(f)
        if not text:
            continue
        if _is_env_or_dockerfile(f):
            found.update(_ENV_FILE.findall(text))
        for m in _ENV_READ.finditer(text):
            key = next((g for g in m.groups() if g), None)
            if key:
                found.add(key)
        for m in _KEY_LIKE_PATTERN.finditer(text):
            found.add(m.group(1))
        if len(found) >= 250:
            break
    return sorted(found - _ENV_IGNORE)[:100]


_WEB_DIR = re.compile(r"""webDir\s*[:=]\s*['"]([^'"]+)['"]""")
_CAPACITOR_CONFIGS = ("capacitor.config.ts", "capacitor.config.js", "capacitor.config.json")


def _hybrid(files: list[Path], root: Path, frameworks: dict[str, str]) -> dict[str, Any] | None:
    """A web app packed as a mobile app (Capacitor / Ionic): it has a web part and native projects.

    Read from the project's own files, so each part can be built and tested the way it is made.
    """
    configs = [f for f in files if f.name in _CAPACITOR_CONFIGS]
    if not configs and "Capacitor" not in frameworks:
        return None
    project = configs[0].parent if configs else root
    web_dir = None
    if configs:
        match = _WEB_DIR.search(_read_text(configs[0]) or "")
        web_dir = match.group(1) if match else None
    scripts: dict[str, Any] = {}
    try:
        scripts = json.loads(_read_text(project / "package.json") or "{}").get("scripts", {})
    except json.JSONDecodeError:
        pass
    inside = lambda f, folder: folder in f.relative_to(project).parts[:-1] if project in f.parents else False  # noqa: E731
    return {
        "framework": "Capacitor" if "Capacitor" in frameworks else "Ionic",
        "projectDir": project.relative_to(root).as_posix() or ".",
        "webDir": web_dir,
        "webBuildCommand": "npm run build" if "build" in scripts else None,
        "hasAndroid": any(f.name in ("gradlew", "build.gradle", "build.gradle.kts") and inside(f, "android") for f in files),
        "hasIos": any(f.name in ("project.pbxproj", "Podfile") and inside(f, "ios") for f in files),
    }


def analyze(root: Path) -> dict[str, Any]:
    files: list[Path] = []
    total_bytes = 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")]
        for name in filenames:
            p = Path(dirpath) / name
            files.append(p)
            try:
                total_bytes += p.stat().st_size
            except OSError:
                pass
            if len(files) >= MAX_SCAN_FILES:
                break
        if len(files) >= MAX_SCAN_FILES:
            break

    rel = lambda p: p.relative_to(root).as_posix()  # noqa: E731

    lang_counts = Counter(LANGUAGES[p.suffix.lower()] for p in files if p.suffix.lower() in LANGUAGES)
    code_total = sum(lang_counts.values()) or 1
    languages = [{"name": n, "files": c, "percent": round(100 * c / code_total)} for n, c in lang_counts.most_common(8)]

    frameworks: dict[str, str] = {}
    dependencies: dict[str, list[str]] = {}
    package_managers: set[str] = set()
    start: list[dict[str, str]] = []

    # JavaScript / TypeScript
    for pkg in [f for f in files if f.name == "package.json"][:20]:
        try:
            data = json.loads(_read_text(pkg) or "{}")
        except json.JSONDecodeError:
            continue
        deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
        dependencies.setdefault("npm", [])
        dependencies["npm"] = sorted(set(dependencies["npm"]) | set(deps))[:300]
        package_managers.add("npm")
        for dep, (label, kind) in NPM_FRAMEWORKS.items():
            if dep in deps:
                frameworks[label] = kind
        for script in ("start", "dev", "serve"):
            if script in data.get("scripts", {}):
                start.append({"command": f"npm run {script}", "source": rel(pkg)})
                break

    # Python
    py = _python_requirements(root, files)
    if py:
        dependencies["python"] = sorted(py)[:300]
        package_managers.add("pip")
    for dep, (label, kind) in PY_FRAMEWORKS.items():
        if dep in py:
            frameworks[label] = kind
    if any(f.name == "manage.py" for f in files):
        frameworks.setdefault("Django", "backend")
        start.append({"command": "python manage.py runserver", "source": "manage.py"})
    # Python code itself: imports reveal frameworks even without a requirements file.
    py_files = [f for f in files if f.suffix == ".py"][:2000]
    local_modules = {f.stem for f in py_files} | {f.parent.name for f in py_files}
    imports: set[str] = set()
    fastapi_found = flask_found = streamlit_found = False
    for f in py_files:
        text = _read_text(f) or ""
        for m in _IMPORT.finditer(text):
            top = (m.group(1) or m.group(2)).split(".")[0]
            imports.add(top)
        if not fastapi_found and (m := re.search(r"^(\w+)\s*=\s*FastAPI\(", text, re.M)):
            fastapi_found = True
            frameworks.setdefault("FastAPI", "backend")
            module = rel(f)[:-3].replace("/", ".")
            start.append({"command": f"uvicorn {module}:{m.group(1)}", "source": rel(f)})
        if not flask_found and re.search(r"^\w+\s*=\s*Flask\(", text, re.M):
            flask_found = True
            frameworks.setdefault("Flask", "backend")
            start.append({"command": f"flask --app {f.stem} run", "source": rel(f)})
        if not streamlit_found and re.search(r"^\s*import streamlit|^\s*from streamlit", text, re.M):
            streamlit_found = True
            frameworks.setdefault("Streamlit", "frontend")
            start.append({"command": f"streamlit run {f.name}", "source": rel(f)})
    third_party = sorted(i for i in imports if i not in sys.stdlib_module_names and i not in local_modules and not i.startswith("_"))
    for mod, label in DESKTOP_GUI.items():
        if mod in imports:
            frameworks.setdefault(label, "desktop")
    for dep, (label, kind) in PY_FRAMEWORKS.items():
        if dep in imports:
            frameworks.setdefault(label, kind)
    if third_party:
        dependencies.setdefault("python", sorted(set(dependencies.get("python", [])) | set(third_party))[:300])

    # Other ecosystems
    for f in files:
        name = f.name
        if name == "pom.xml" or name.startswith("build.gradle"):
            package_managers.add("maven" if name == "pom.xml" else "gradle")
            if "spring-boot" in (_read_text(f) or ""):
                frameworks["Spring Boot"] = "backend"
        elif name == "go.mod":
            package_managers.add("go")
            text = _read_text(f) or ""
            for mod, label in (("gin-gonic/gin", "Gin"), ("labstack/echo", "Echo"), ("gofiber/fiber", "Fiber")):
                if mod in text:
                    frameworks[label] = "backend"
        elif name == "Gemfile":
            package_managers.add("bundler")
            if "rails" in (_read_text(f) or ""):
                frameworks["Rails"] = "fullstack"
        elif name == "composer.json":
            package_managers.add("composer")
            text = _read_text(f) or ""
            if "laravel/framework" in text:
                frameworks["Laravel"] = "fullstack"
            if "symfony/" in text:
                frameworks["Symfony"] = "backend"
        elif name.endswith(".csproj") and "Microsoft.AspNetCore" in (_read_text(f) or ""):
            frameworks["ASP.NET Core"] = "backend"
        elif name == "Procfile":
            for line in (_read_text(f) or "").splitlines():
                if line.startswith("web:"):
                    start.append({"command": line[4:].strip()[:200], "source": "Procfile"})
        elif name == "pubspec.yaml":
            package_managers.add("pub")
            text = _read_text(f) or ""
            if "flutter" in text:
                frameworks["Flutter"] = "mobile"
        elif name == "AndroidManifest.xml":
            frameworks.setdefault("Android", "mobile")
        elif name in ("build.gradle", "build.gradle.kts"):
            text = _read_text(f) or ""
            if "com.android.application" in text or "org.jetbrains.kotlin.android" in text:
                frameworks.setdefault("Android", "mobile")
        elif name == "Podfile":
            package_managers.add("cocoapods")
            frameworks.setdefault("iOS", "mobile")
        elif name == "Info.plist" and ("Payload" in rel(f) or any(p.name.endswith(".xcodeproj") for p in root.iterdir())):
            frameworks.setdefault("iOS", "mobile")

    # Plain PHP sites (no framework): pages served by a PHP web server.
    if not {"Laravel", "Symfony"} & set(frameworks) and any(f.name == "index.php" for f in files):
        frameworks["PHP"] = "fullstack"

    env_vars = _env_vars(files)

    container_files = [rel(f) for f in files if f.name == "Dockerfile" or re.match(r"(docker-)?compose\.ya?ml$", f.name)][:20]
    if any("compose" in c for c in container_files):
        start.append({"command": "docker compose up", "source": next(c for c in container_files if "compose" in c)})

    api_specs = []
    for f in files:
        if SPEC_NAME.search(f.name) and (info := _spec_info(f)):
            api_specs.append({"path": rel(f), **info})
        if len(api_specs) >= 10:
            break
    runtime_spec = None
    if "FastAPI" in frameworks:
        runtime_spec = "/openapi.json"

    test_configs = []
    for f in files:
        rpath = rel(f)
        if ".maestro/" in rpath and f.suffix.lower() in (".yaml", ".yml"):
            test_configs.append({"tool": "Maestro", "path": rpath})
            continue
        if f.name.startswith(".detoxrc"):
            test_configs.append({"tool": "Detox", "path": rpath})
            continue
        for stem, tool in TEST_FILES.items():
            if f.name.startswith(stem):
                test_configs.append({"tool": tool, "path": rpath})
                break
    test_configs = test_configs[:20]

    kinds = set(frameworks.values())
    has_html = any(f.name == "index.html" for f in files)
    is_mobile_binary = (root / "AndroidManifest.xml").is_file() or (root / "BundleConfig.pb").is_file() or (root / "Payload").is_dir()
    if is_mobile_binary:
        app_type = "mobile-artifact"
    elif "mobile" in kinds and not kinds & {"backend", "fullstack"}:
        app_type = "mobile-app"
    elif "mobile" in kinds and "backend" in kinds:
        app_type = "mobile-app"
    elif "desktop" in kinds and not kinds & {"frontend", "backend", "fullstack"}:
        app_type = "desktop"
    elif ("frontend" in kinds and "backend" in kinds) or "fullstack" in kinds or ("backend" in kinds and has_html):
        # A backend that ships HTML pages (e.g. Flask/Django templates) serves a UI too.
        app_type = "full-stack"
    elif "frontend" in kinds or (has_html and "backend" not in kinds):
        app_type = "web-frontend"
    elif "backend" in kinds:
        app_type = "backend-api"
    elif files:
        app_type = "library"
    else:
        app_type = "unknown"

    has_frontend = bool(
        is_mobile_binary
        or "frontend" in kinds
        or "mobile" in kinds
        or "fullstack" in kinds
        or "desktop" in kinds
        or has_html
    )
    has_backend = bool(("backend" in kinds or "fullstack" in kinds) and not is_mobile_binary)
    if has_frontend and has_backend:
        arch_scope = "full-stack"
    elif has_frontend:
        arch_scope = "frontend-only"
    elif has_backend:
        arch_scope = "backend-only"
    else:
        arch_scope = "unknown"

    folder_entries: set[str] = set()
    for f in files[:500]:
        r = rel(f)
        parts = r.split("/")
        for depth in range(1, len(parts)):
            folder_entries.add("/".join(parts[:depth]) + "/")
        if len(parts) <= 3:
            folder_entries.add(r)
    folder_tree = sorted(folder_entries, key=lambda s: (s.count("/"), not s.endswith("/"), s))[:200]

    return {
        "analyzedAt": datetime.now(UTC).isoformat(),
        "fileCount": len(files),
        "totalBytes": total_bytes,
        "truncated": len(files) >= MAX_SCAN_FILES,
        "languages": languages,
        "frameworks": sorted(frameworks),
        "applicationType": app_type,
        "hasFrontend": has_frontend,
        "hasBackend": has_backend,
        "architectureScope": arch_scope,
        "packageManagers": sorted(package_managers),
        "dependencyCounts": {k: len(v) for k, v in dependencies.items()},
        "dependencies": dependencies,
        "startCommands": start[:10],
        "apiSpecs": api_specs,
        "runtimeApiSpec": runtime_spec,
        "testConfigs": test_configs,
        "containerFiles": container_files,
        "hybrid": _hybrid(files, root, frameworks),
        "envVars": env_vars,
        "folderTree": folder_tree,
        "runnable": {"status": "blocked", "reason": "Sandbox not set up"},
    }

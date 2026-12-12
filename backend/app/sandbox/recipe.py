"""Decide how to build and start an app in a container. Reads files only; runs nothing.

1. Find the app's folder: the source root, or the one subfolder that holds the app
   (repos often keep the app in e.g. "backend/" or "My App/").
2. Pick a recipe: the repo's own Dockerfile, else a generated one for Node, Python
   (FastAPI, Flask, Django, Streamlit, Procfile) or a static HTML site.
Desktop programs, libraries and unknown stacks are reported as unsupported with a reason.
"""

import json
import re
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from .services import LABELS as SERVICE_LABELS
from .services import Service
from .services import detect as detect_services

# Pinned base images for generated Dockerfiles. The project's own version is used when it says one.
NODE_IMAGE = "node:22.14.0-alpine"
PYTHON_IMAGE = "python:3.12.8-slim"
PYTHON_IMAGES = {
    "3.8": "python:3.8.20-slim", "3.9": "python:3.9.21-slim", "3.10": "python:3.10.16-slim",
    "3.11": "python:3.11.11-slim", "3.12": PYTHON_IMAGE, "3.13": "python:3.13.1-slim",
}  # fmt: skip
NODE_IMAGES = {
    12: "node:12.22.12-alpine", 14: "node:14.21.3-alpine", 16: "node:16.20.2-alpine",
    18: "node:18.20.5-alpine", 20: "node:20.18.1-alpine", 22: NODE_IMAGE,
}  # fmt: skip
NODE_LTS = {"argon": 4, "boron": 6, "carbon": 8, "dubnium": 10, "erbium": 12, "fermium": 14, "gallium": 16, "hydrogen": 18, "iron": 20, "jod": 22}
# Old Python projects: retried once with an older Python and build tools when the log shows one of these.
LEGACY_PYTHON = "3.8"
LEGACY_SIGNATURES = ("use_2to3 is invalid", "error in setup command: use_2to3", "invalid command 'bdist_wheel'", "has no attribute 'ensure_str'",
                     "ImportError: cannot import name 'Feature' from 'setuptools'", "No module named 'distutils'")  # fmt: skip

# Ports probed when the app's port isn't declared. The first one that answers wins.
COMMON_PORTS = [3000, 8000, 8080, 5000, 80, 4200, 5173]
MAX_PORTS = 8

DOCKERIGNORE = "\n".join([".git", "node_modules", ".venv", "venv", "__pycache__", "*.pyc", ".env", ".env.*", "dist", "build", ".next"]) + "\n"

SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "env", "__pycache__", "dist", "build", ".next", "tests", "test", "docs"}
MARKERS = ("Dockerfile", "package.json", "requirements.txt", "pyproject.toml", "manage.py", "index.php", "artisan", "composer.json")
PHP_IMAGE = "php:8.3.14-apache"

# Import name -> pip package, where they differ. Anything else is installed under its import name.
PIP_NAMES = {
    "dotenv": "python-dotenv", "flask_cors": "flask-cors", "flask_sqlalchemy": "flask-sqlalchemy",
    "flask_login": "flask-login", "flask_wtf": "flask-wtf", "flask_migrate": "flask-migrate", "flask_socketio": "flask-socketio",
    "google": "google-generativeai", "genai": "google-genai", "sklearn": "scikit-learn", "cv2": "opencv-python-headless",
    "PIL": "pillow", "yaml": "pyyaml", "bs4": "beautifulsoup4", "jwt": "pyjwt", "dateutil": "python-dateutil",
    "multipart": "python-multipart", "jose": "python-jose", "psycopg2": "psycopg2-binary", "MySQLdb": "mysqlclient",
    "magic": "python-magic", "docx": "python-docx", "pptx": "python-pptx", "fitz": "pymupdf", "serial": "pyserial",
    "telegram": "python-telegram-bot", "discord": "discord.py", "Crypto": "pycryptodome", "attr": "attrs",
}
DESKTOP_IMPORTS = {"tkinter", "PyQt5", "PyQt6", "PySide2", "PySide6", "pygame", "kivy", "wx", "customtkinter"}
_IMPORT = re.compile(r"^\s*(?:from\s+([A-Za-z_][\w.]*)\s+import|import\s+([A-Za-z_][\w.]*))", re.M)
_PKG_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


class Unsupported(Exception):
    """The app can't be built automatically; the message says why, in plain words."""


@dataclass
class Recipe:
    kind: str  # dockerfile | node | python | static
    ports: list[int]
    dockerfile: str | None = None  # generated content; None = use the repo's Dockerfile
    env: dict[str, str] = field(default_factory=dict)
    subdir: str = ""  # app folder relative to the source root ("" = root); the build context
    note: str | None = None
    services: list[Service] = field(default_factory=list)  # databases started next to the app
    service_env: dict[str, str] = field(default_factory=dict)  # how the app reaches them (DATABASE_URL, …)
    ignore: list[str] = field(default_factory=list)  # extra .dockerignore lines for the generated build
    companion: "Recipe | None" = None  # optional companion service (e.g. backend alongside frontend)


def _read(path: Path, limit: int = 512 * 1024) -> str:
    try:
        if path.stat().st_size > limit:
            return ""
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _ports(preferred: list[int]) -> list[int]:
    seen: list[int] = []
    for p in preferred + COMMON_PORTS:
        if 0 < p < 65536 and p not in seen:
            seen.append(p)
    return seen[:MAX_PORTS]


def _exposed(dockerfile_text: str) -> list[int]:
    ports = []
    for m in re.finditer(r"^\s*EXPOSE\s+(.+)$", dockerfile_text, re.M | re.I):
        for token in m.group(1).split():
            num = token.split("/")[0]
            if num.isdigit():
                ports.append(int(num))
    return ports


def _py_files(folder: Path, limit: int = 500) -> list[Path]:
    out: list[Path] = []
    for p in sorted(folder.rglob("*.py")):
        if any(part in SKIP_DIRS for part in p.relative_to(folder).parts[:-1]):
            continue
        out.append(p)
        if len(out) >= limit:
            break
    return out


def _has_web_entry(folder: Path) -> bool:
    for p in _py_files(folder, 200):
        text = _read(p)
        if re.search(r"^\w+\s*=\s*(FastAPI|Flask)\(", text, re.M) or re.search(r"^\s*(import|from) streamlit", text, re.M):
            return True
    return False


def find_app_root(root: Path) -> Path:
    """The source root if it holds the app, else the single best subfolder (up to 2 levels deep)."""
    if any((root / m).is_file() for m in MARKERS) or _has_web_entry_top(root) or (root / "index.html").is_file():
        return root
    candidates: list[Path] = []
    static: list[Path] = []
    for depth_glob in ("*", "*/*"):
        for d in sorted(root.glob(depth_glob)):
            if not d.is_dir() or any(part in SKIP_DIRS or part.startswith(".") for part in d.relative_to(root).parts):
                continue
            if any((d / m).is_file() for m in MARKERS) or _has_web_entry_top(d):
                candidates.append(d)
            elif (d / "index.html").is_file():
                static.append(d)
        if candidates:
            break
    if not candidates and len(static) == 1:
        return static[0]  # a plain HTML site in a subfolder
    if len(candidates) == 1:
        return candidates[0]
    if candidates:
        # Several apps (e.g. frontend + backend): prefer the one with a Dockerfile, then the backend.
        for pick in (lambda d: (d / "Dockerfile").is_file(), lambda d: d.name.lower() in ("backend", "api", "server")):
            chosen = [d for d in candidates if pick(d)]
            if len(chosen) == 1:
                return chosen[0]
        return candidates[0]
    return root


def _has_web_entry_top(folder: Path) -> bool:
    """A web entry point directly in this folder (not in subfolders)."""
    for p in sorted(folder.glob("*.py"))[:50]:
        text = _read(p)
        if re.search(r"^\w+\s*=\s*(FastAPI|Flask)\(", text, re.M) or re.search(r"^\s*(import|from) streamlit", text, re.M):
            return True
    return False


def python_version(app: Path) -> tuple[str, str | None]:
    """(major.minor, where it came from). Defaults to 3.12. Python 2 is refused."""
    checks: list[tuple[str, str]] = []
    if (v := _read(app / ".python-version").strip().splitlines()):
        checks.append((v[0], ".python-version"))
    if m := re.search(r"python-(\d+\.\d+)", _read(app / "runtime.txt")):
        checks.append((m.group(1), "runtime.txt"))
    if m := re.search(r"python_version\s*=\s*['\"](\d+\.\d+)", _read(app / "Pipfile")):
        checks.append((m.group(1), "Pipfile"))
    if m := re.search(r"requires-python\s*=\s*['\"]([^'\"]+)['\"]", _read(app / "pyproject.toml")):
        checks.append((m.group(1), "pyproject.toml"))
    if m := re.search(r"python_requires\s*=\s*['\"]([^'\"]+)['\"]", _read(app / "setup.py")):
        checks.append((m.group(1), "setup.py"))
    for spec, source in checks:
        version = _pick_python(spec)
        if version == "2":
            raise Unsupported("Python 2 apps aren't supported")
        if version:
            return version, source
    return "3.12", None


def _pick_python(spec: str) -> str | None:
    """'3.9.18' -> 3.9; '>=3.8,<3.11' -> 3.10 (newest allowed); '~=3.10' -> 3.10; '2.7' -> '2'."""
    spec = spec.strip()
    if re.match(r"^(python-?)?2(\.\d+)*$", spec):
        return "2"
    if m := re.match(r"^(?:python-?)?(3\.\d+)(?:\.\d+)?$", spec):
        return m.group(1) if m.group(1) in PYTHON_IMAGES else None
    allowed = [v for v in PYTHON_IMAGES if _satisfies(v, spec)]
    return max(allowed, key=lambda v: int(v.split(".")[1])) if allowed else None


def _satisfies(version: str, spec: str) -> bool:
    minor = int(version.split(".")[1])
    for part in spec.split(","):
        m = re.match(r"^\s*(>=|<=|==|!=|~=|>|<|\^)?\s*3\.(\d+)", part)
        if not m:
            continue
        op, n = m.group(1) or "==", int(m.group(2))
        ok = {">=": minor >= n, ">": minor > n, "<=": minor <= n, "<": minor < n, "==": minor == n, "!=": minor != n,
              "~=": minor >= n, "^": minor >= n}[op]  # fmt: skip
        if not ok:
            return False
    return True


def node_version(app: Path) -> tuple[int, str | None]:
    """(major, where it came from). Defaults to 22."""
    sources: list[tuple[str, str]] = []
    for name in (".nvmrc", ".node-version"):
        if (v := _read(app / name).strip()):
            sources.append((v.splitlines()[0], name))
    try:
        data = json.loads(_read(app / "package.json") or "{}")
    except json.JSONDecodeError:
        data = {}
    if isinstance(data.get("volta"), dict) and data["volta"].get("node"):
        sources.append((str(data["volta"]["node"]), "package.json volta"))
    if isinstance(data.get("engines"), dict) and data["engines"].get("node"):
        sources.append((str(data["engines"]["node"]), "package.json engines"))
    for spec, source in sources:
        if (major := _pick_node(spec)) is not None:
            return major, source
    return 22, None


def _pick_node(spec: str) -> int | None:
    s = spec.strip().lower().lstrip("v")
    if s in ("lts/*", "node", "latest", "stable", "*"):
        return 22
    if s.startswith("lts/"):
        major = NODE_LTS.get(s[4:])
        return _nearest_node(major) if major else None
    if re.match(r"^\s*>=?\s*\d", s):  # a minimum only: the newest supported version satisfies it
        return 22
    if m := re.search(r"(\d+)", s):
        return _nearest_node(int(m.group(1)))
    return None


def _nearest_node(major: int) -> int:
    """The supported version closest to what was asked, never lower than asked if possible."""
    higher = [v for v in NODE_IMAGES if v >= major]
    return min(higher) if higher else max(NODE_IMAGES)


def _find_companion(root: Path, primary: Path) -> Path | None:
    """If the repo has both a frontend and a backend folder, return the companion folder."""
    p_name = primary.name.lower()
    want_backend = p_name not in ("backend", "api", "server")
    names = ("backend", "server", "api") if want_backend else ("frontend", "client", "web")
    for name in names:
        cand = root / name
        # Beside an app at the root, a folder is a second app only with its own manifest;
        # otherwise it is just a package of the root app (e.g. api/main.py).
        if cand.is_dir() and cand != primary and (
            any((cand / m).is_file() for m in MARKERS) or (primary != root and _has_web_entry_top(cand))
        ):
            return cand
    return None


def _compose_folders(root: Path) -> list[Path]:
    """Extract build context folders from docker-compose.yml / compose.yml if present."""
    for fname in ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"):
        f = root / fname
        if not f.is_file():
            continue
        text = _read(f)
        contexts = re.findall(r"^\s*context\s*:\s*([^\s#]+)", text, re.M)
        builds = re.findall(r"^\s*build\s*:\s*([^\s#\n{]+)", text, re.M)
        folders: list[Path] = []
        for raw in contexts + builds:
            rel = raw.strip().strip("'\"")
            p = (root / rel).resolve()
            if p.is_dir() and p not in folders:
                folders.append(p)
        if folders:
            return folders
    return []


def plan(root: Path, discovery: dict, legacy: bool = False) -> Recipe:
    app = find_app_root(root)
    subdir = app.relative_to(root).as_posix() if app != root else ""
    try:
        recipe = _plan_folder(app, discovery, legacy)
    except Unsupported:
        compose_dirs = _compose_folders(root)
        if not compose_dirs:
            raise
        app = compose_dirs[0]
        subdir = app.relative_to(root).as_posix() if app != root else ""
        recipe = _plan_folder(app, discovery, legacy)

    if recipe.kind != "static":
        recipe.services, recipe.service_env = detect_services(app)
        if recipe.services:
            started = ", ".join(SERVICE_LABELS[s.kind] for s in recipe.services)
            recipe.note = f"{started} started" + (f" · {recipe.note}" if recipe.note else "")
            recipe.note = recipe.note.replace("PHP on Apache · no database started", "PHP on Apache")
    recipe.subdir = subdir
    if (discovery or {}).get("hybrid"):
        recipe.ignore = ["android", "ios"]  # the web image doesn't need the native projects
        recipe.note = "Web part of a hybrid app" + (f" · {recipe.note}" if recipe.note else "")
    if subdir:
        recipe.note = f"App found in '{subdir}'" + (f" · {recipe.note}" if recipe.note else "")

    _add_companion(root, app, recipe, discovery, legacy)
    return recipe


FRONTEND_NAMES = ("frontend", "client", "web")
BACKEND_NAMES = ("backend", "server", "api")


def _add_companion(root: Path, app: Path, recipe: Recipe, discovery: dict, legacy: bool) -> None:
    """A repo with a separate frontend and backend runs both. The frontend becomes the main app
    (it is what a visitor opens) and the backend its companion, in the same network namespace, so
    they reach each other on localhost. `recipe` is changed in place."""
    if app == root and (root / "Dockerfile").is_file():
        return  # the repo's own root Dockerfile builds the whole app
    other = _find_companion(root, app) or next((d for d in _compose_folders(root) if d != app and d != root.resolve()), None)
    if other is None or other.resolve() == app.resolve():
        return
    comp = _plan_folder(other, discovery, legacy)  # Unsupported here is a real failure: half an app isn't the app
    comp.subdir = other.resolve().relative_to(root.resolve()).as_posix()
    main = Recipe(**{f: getattr(recipe, f) for f in recipe.__dataclass_fields__})
    if app.name.lower() in BACKEND_NAMES or other.name.lower() in FRONTEND_NAMES:
        main, comp = comp, main
    if main.kind == "static" and main.ports[0] == comp.ports[0]:
        port = 3000 if comp.ports[0] != 3000 else 8000
        main.dockerfile = main.dockerfile.replace("8000", str(port))
        main.ports = [port]
    elif main.kind == "node" and main.dockerfile and main.ports[0] == comp.ports[0]:
        port = 5173 if comp.ports[0] != 5173 else 4000
        main.dockerfile = main.dockerfile.replace(str(main.ports[0]), str(port))
        main.env = {**main.env, "PORT": str(port)}
        main.ports = [port] + [p for p in main.ports if p != comp.ports[0] and p != port]
    elif comp.kind == "node" and comp.dockerfile and main.ports[0] == comp.ports[0]:
        port = 4000 if main.ports[0] != 4000 else 8000
        comp.dockerfile = comp.dockerfile.replace(str(comp.ports[0]), str(port))
        comp.env = {**comp.env, "PORT": str(port)}
        comp.ports = [port] + [p for p in comp.ports if p != main.ports[0] and p != port]
    backend_port = comp.ports[0]
    if main.ports[0] == backend_port:
        raise Unsupported(f"The frontend and the backend both use port {backend_port}. Give one a different EXPOSE port.")
    # Databases either part needs are started once and both get the connection settings.
    services = {s.kind: s for s in main.services}
    env = dict(main.service_env)
    for folder in (app, other):
        if (folder == app and recipe.kind == "static") or (folder == other and _plan_folder(other, discovery, legacy).kind == "static"):
            continue
        found, found_env = detect_services(folder)
        for service in found:
            services.setdefault(service.kind, service)
        env = {**found_env, **env}
    main.services, main.service_env = list(services.values()), env
    main.ports = [p for p in main.ports if p != backend_port][: MAX_PORTS - 1]
    main.companion = comp
    main.note = f"Full-stack: frontend '{main.subdir or '.'}' + backend '{comp.subdir or '.'}'"
    for f in recipe.__dataclass_fields__:
        setattr(recipe, f, getattr(main, f))


def _plan_folder(app: Path, discovery: dict, legacy: bool = False) -> Recipe:
    dockerfile = app / "Dockerfile"
    if dockerfile.is_file():
        return Recipe(kind="dockerfile", ports=_ports(_exposed(_read(dockerfile))))

    if (app / "artisan").is_file():
        raise Unsupported("Laravel apps aren't supported yet")
    if (app / "index.php").is_file():
        return _php()

    if (app / "package.json").is_file():
        return _node(app, app / "package.json")

    py = _py_files(app)
    if (app / "requirements.txt").is_file() or (app / "pyproject.toml").is_file() or (app / "manage.py").is_file() or py:
        imports = _imports(py)
        if imports & DESKTOP_IMPORTS and not _has_web_entry(app):
            raise Unsupported("Desktop app (opens a window) · no web server to test")
        if py and not _has_web_entry(app) and not (app / "manage.py").is_file() and not _procfile(app):
            if (app / "index.html").is_file():
                return _static()
            raise Unsupported("No web server found in the Python code")
        return _python(app, py, imports, legacy)

    if (app / "index.html").is_file():
        return _static()
    if any("compose" in c for c in discovery.get("containerFiles", [])):
        raise Unsupported("Compose apps aren't supported yet")
    if discovery.get("applicationType") == "library":
        raise Unsupported("No web server found")
    raise Unsupported("Can't tell how to start this app")


def _imports(files: list[Path]) -> set[str]:
    names: set[str] = set()
    for f in files:
        for m in _IMPORT.finditer(_read(f)):
            names.add((m.group(1) or m.group(2)).split(".")[0])
    return names


def _procfile(app: Path) -> str | None:
    for line in _read(app / "Procfile").splitlines():
        if line.startswith("web:"):
            return line[4:].strip()[:200] or None
    return None


def _node(root: Path, package: Path) -> Recipe:
    try:
        data = json.loads(_read(package) or "{}")
    except json.JSONDecodeError as exc:
        raise Unsupported("package.json is not valid JSON") from exc
    scripts = data.get("scripts") or {}
    deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}

    if "start" in scripts:
        cmd = '["npm", "start"]'
    elif "dev" in scripts and "vite" in deps:
        cmd = '["npm", "run", "dev", "--", "--host", "0.0.0.0", "--port", "3000"]'
    elif "dev" in scripts and "next" in deps:
        cmd = '["npm", "run", "dev", "--", "-H", "0.0.0.0", "-p", "3000"]'
    else:
        raise Unsupported("No start script in package.json")

    install = "npm ci" if (root / "package-lock.json").is_file() else "npm install"
    build = "RUN npm run build --if-present\n" if "build" in scripts and "start" in scripts else ""
    major, source = node_version(root)
    text = (
        f"FROM {NODE_IMAGES[major]}\n"
        "WORKDIR /app\n"
        # Files are copied with their final owner: a recursive chown afterwards copies every file again
        # (minutes for a large node_modules). The package cache is kept between builds.
        "RUN chown node:node /app\n"
        "USER node\n"
        "COPY --chown=node:node package*.json ./\n"
        f"RUN --mount=type=cache,target=/home/node/.npm,uid=1000,gid=1000 {install} --no-audit --no-fund\n"
        "COPY --chown=node:node . .\n"
        f"{build}"
        "ENV PORT=3000 HOST=0.0.0.0\n"
        "EXPOSE 3000\n"
        f"CMD {cmd}\n"
    )
    note = f"Node {major} ({source})" if source else None
    return Recipe(kind="node", ports=_ports([3000]), dockerfile=text, env={"PORT": "3000", "HOST": "0.0.0.0"}, note=note)


def _module(app: Path, path: Path) -> str:
    rel = path.relative_to(app).with_suffix("").as_posix()
    if not re.fullmatch(r"[A-Za-z_][\w/]*", rel):
        raise Unsupported("Can't read the app's start command")
    return rel.replace("/", ".")


def _python(app: Path, py: list[Path], imports: set[str], legacy: bool = False) -> Recipe:
    extra: list[str] = []
    note = None
    cmd = None
    for p in py:
        text = _read(p)
        if m := re.search(r"^(\w+)\s*=\s*FastAPI\(", text, re.M):
            cmd = f'["python", "-m", "uvicorn", "{_module(app, p)}:{m.group(1)}", "--host", "0.0.0.0", "--port", "8000"]'
            extra = ["uvicorn"]
            break
        if m := re.search(r"^(\w+)\s*=\s*Flask\(", text, re.M):
            cmd = f'["python", "-m", "flask", "--app", "{_module(app, p)}:{m.group(1)}", "run", "--host", "0.0.0.0", "--port", "8000"]'
            extra = ["flask"]
            break
        if re.search(r"^\s*(import|from) streamlit", text, re.M):
            rel = p.relative_to(app).as_posix()
            if not re.fullmatch(r"[\w./-]+", rel):
                raise Unsupported("Can't read the app's start command")
            cmd = json.dumps(["python", "-m", "streamlit", "run", rel, "--server.port", "8000", "--server.address", "0.0.0.0", "--server.headless", "true"])
            extra = ["streamlit"]
            break
    if cmd is None and (app / "manage.py").is_file():
        # Create the tables first; if that fails the app still starts and the log shows why.
        cmd = json.dumps(["sh", "-c", "python manage.py migrate --noinput || echo 'AgnoGuard: migrate failed'; "
                                      "exec python manage.py runserver 0.0.0.0:8000 --noreload"])  # fmt: skip
    if cmd is None and (procfile := _procfile(app)):
        # The Procfile command is the app's own instruction; it runs only inside the container.
        cmd = json.dumps(["sh", "-c", procfile])
    if cmd is None:
        raise Unsupported("Can't tell how to start this app")

    if (app / "requirements.txt").is_file():
        install = "COPY requirements.txt ./\nRUN pip install --no-cache-dir -r requirements.txt\nCOPY . .\n"
    elif _installable(app):
        install = "COPY . .\nRUN pip install --no-cache-dir .\n"
    else:
        # No dependency file: install what the code imports.
        local = {p.stem for p in py} | {p.parent.name for p in py}
        guessed = sorted({PIP_NAMES.get(i, i) for i in imports if i not in sys.stdlib_module_names and i not in local and not i.startswith("_")})
        guessed = [g for g in guessed if _PKG_NAME.match(g)]
        extra = sorted(set(extra) | set(guessed))
        install = "COPY . .\n"
        note = "No requirements.txt · packages taken from imports"
    packages = _system_packages(app)
    version, source = (LEGACY_PYTHON, "compatibility mode") if legacy else python_version(app)
    notes = [n for n in (note, f"Python {version}" + (f" ({source})" if source else "") if source else None) if n]
    # Compatibility mode: old setuptools that still supports Python 2-era packages, used for every build.
    legacy_tools = 'RUN pip install --no-cache-dir "setuptools<58" "wheel<0.38" "pip<24.1"\nENV PIP_NO_BUILD_ISOLATION=1\n' if legacy else ""
    text = (
        f"FROM {PYTHON_IMAGES[version]}\n"
        "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000\n"
        + (f"RUN apt-get update && apt-get install -y --no-install-recommends {' '.join(packages)} && rm -rf /var/lib/apt/lists/*\n" if packages else "")
        + legacy_tools
        + "WORKDIR /app\n"
        f"{install}"
        + (f"RUN pip install --no-cache-dir {' '.join(extra)}\n" if extra else "")
        + "RUN useradd --create-home --uid 10001 app && chown -R app /app\n"
        "USER app\n"
        "EXPOSE 8000\n"
        f"CMD {cmd}\n"
    )
    return Recipe(kind="python", ports=_ports([8000]), dockerfile=text, env={"PORT": "8000"}, note=" · ".join(notes) or None)


def _php() -> Recipe:
    """Plain PHP site on Apache with MySQL drivers. When the code uses MySQL, a MySQL container is
    started next to it (services.py); "localhost" reaches it through the shared socket."""
    text = (
        f"FROM {PHP_IMAGE}\n"
        "RUN docker-php-ext-install mysqli pdo_mysql\n"
        'RUN printf "mysqli.default_socket=/var/run/mysqld/mysqld.sock\\npdo_mysql.default_socket=/var/run/mysqld/mysqld.sock\\n"'
        " > /usr/local/etc/php/conf.d/agnoguard-mysql.ini\n"
        "COPY . /var/www/html/\n"
        "RUN chown -R www-data:www-data /var/www/html\n"
        "EXPOSE 80\n"
    )
    return Recipe(kind="php", ports=[80, 8080], dockerfile=text, note="PHP on Apache · no database started")


def _system_packages(app: Path) -> list[str]:
    """OS packages pip needs for what the requirements ask for (the slim image has none of these)."""
    reqs = (_read(app / "requirements.txt") + "\n" + _read(app / "pyproject.toml")).lower()
    names = {re.split(r"[<>=!~\[; @]", line.strip(), maxsplit=1)[0] for line in reqs.splitlines() if line.strip() and not line.strip().startswith("#")}
    packages: set[str] = set()
    if "git+" in reqs:  # packages installed straight from a Git repository
        packages.add("git")
    if "mysqlclient" in names:
        packages |= {"build-essential", "pkg-config", "default-libmysqlclient-dev"}
    if "psycopg2" in names:  # the source build (psycopg2-binary needs nothing)
        packages |= {"build-essential", "libpq-dev"}
    return sorted(packages)


def _static() -> Recipe:
    text = (
        f"FROM {PYTHON_IMAGE}\n"
        "WORKDIR /site\n"
        "COPY . .\n"
        "RUN useradd --uid 10001 web && chown -R web /site\n"
        "USER web\n"
        "EXPOSE 8000\n"
        'CMD ["python", "-m", "http.server", "8000", "--bind", "0.0.0.0"]\n'
    )
    return Recipe(kind="static", ports=[8000], dockerfile=text)


def _installable(root: Path) -> bool:
    try:
        data = tomllib.loads(_read(root / "pyproject.toml"))
    except tomllib.TOMLDecodeError:
        return False
    return "build-system" in data or "project" in data

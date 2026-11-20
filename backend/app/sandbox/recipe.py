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

# Pinned base images for generated Dockerfiles.
NODE_IMAGE = "node:22.12-alpine"
PYTHON_IMAGE = "python:3.12.8-slim"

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


def plan(root: Path, discovery: dict) -> Recipe:
    app = find_app_root(root)
    subdir = app.relative_to(root).as_posix() if app != root else ""
    recipe = _plan_folder(app, discovery)
    recipe.subdir = subdir
    if subdir:
        recipe.note = f"App found in '{subdir}'" + (f" · {recipe.note}" if recipe.note else "")
    return recipe


def _plan_folder(app: Path, discovery: dict) -> Recipe:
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
        return _python(app, py, imports)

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
    text = (
        f"FROM {NODE_IMAGE}\n"
        "WORKDIR /app\n"
        "COPY package*.json ./\n"
        f"RUN {install} --no-audit --no-fund\n"
        "COPY . .\n"
        f"{build}"
        "RUN chown -R node:node /app\n"
        "ENV PORT=3000 HOST=0.0.0.0\n"
        "USER node\n"
        "EXPOSE 3000\n"
        f"CMD {cmd}\n"
    )
    return Recipe(kind="node", ports=_ports([3000]), dockerfile=text, env={"PORT": "3000", "HOST": "0.0.0.0"})


def _module(app: Path, path: Path) -> str:
    rel = path.relative_to(app).with_suffix("").as_posix()
    if not re.fullmatch(r"[A-Za-z_][\w/]*", rel):
        raise Unsupported("Can't read the app's start command")
    return rel.replace("/", ".")


def _python(app: Path, py: list[Path], imports: set[str]) -> Recipe:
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
        cmd = '["python", "manage.py", "runserver", "0.0.0.0:8000", "--noreload"]'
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
    text = (
        f"FROM {PYTHON_IMAGE}\n"
        "ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=8000\n"
        + (f"RUN apt-get update && apt-get install -y --no-install-recommends {' '.join(packages)} && rm -rf /var/lib/apt/lists/*\n" if packages else "")
        + "WORKDIR /app\n"
        f"{install}"
        + (f"RUN pip install --no-cache-dir {' '.join(extra)}\n" if extra else "")
        + "RUN useradd --create-home --uid 10001 app && chown -R app /app\n"
        "USER app\n"
        "EXPOSE 8000\n"
        f"CMD {cmd}\n"
    )
    return Recipe(kind="python", ports=_ports([8000]), dockerfile=text, env={"PORT": "8000"}, note=note)


def _php() -> Recipe:
    """Plain PHP site on Apache. MySQL drivers are installed, but no database is started:
    pages that need one will show errors, and tests will report them."""
    text = (
        f"FROM {PHP_IMAGE}\n"
        "RUN docker-php-ext-install mysqli pdo_mysql\n"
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

"""Databases and caches started next to the app in the sandbox.

Detected from the project's dependencies and code. Each service runs in its own container that
shares the app's network, so the app reaches it at `localhost` (common in student and legacy
projects that hard-code it). MySQL and Postgres sockets are shared through a per-product Docker
volume, so "localhost" socket connections (PHP mysqli, Django HOST='') work as well.

Access is open inside the sandbox (no passwords needed): the containers aren't reachable from
outside this machine, and they are deleted with the sandbox.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

POSTGRES_IMAGE = "postgres:16.6-alpine"
MYSQL_IMAGE = "mysql:8.4.3"
MONGO_IMAGE = "mongo:7.0.16"
REDIS_IMAGE = "redis:7.4.1-alpine"

MAX_DUMP_BYTES = 20 * 1024 * 1024
MAX_DUMPS = 10
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,62}$")

PY_DRIVERS = {
    "postgres": {"psycopg2", "psycopg2-binary", "psycopg", "psycopg-binary", "asyncpg", "pg8000"},
    "mysql": {"mysqlclient", "pymysql", "mysql-connector-python", "aiomysql", "mysql-connector"},
    "mongo": {"pymongo", "motor", "mongoengine", "djongo"},
    "redis": {"redis", "django-redis", "aioredis", "rq"},
}
NPM_DRIVERS = {
    "postgres": {"pg", "postgres", "pg-promise"},
    "mysql": {"mysql", "mysql2"},
    "mongo": {"mongodb", "mongoose"},
    "redis": {"redis", "ioredis", "bull", "bullmq"},
}


LABELS = {"postgres": "PostgreSQL", "mysql": "MySQL", "mongo": "MongoDB", "redis": "Redis"}


@dataclass
class Service:
    kind: str  # postgres | mysql | mongo | redis
    image: str
    port: int
    env: dict[str, str]
    health: list[str]  # run inside the service container; exit 0 = ready
    socket_dir: str | None = None  # shared with the app through a volume
    dumps: list[Path] = field(default_factory=list)  # .sql files loaded on first start


@dataclass
class Database:
    """What the app needs: name/user/password found in the project, or defaults."""

    name: str = "app"
    user: str | None = None
    password: str = ""


def _read(path: Path, limit: int = 512 * 1024) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.stat().st_size <= limit else ""
    except OSError:
        return ""


def _python_deps(app: Path) -> set[str]:
    text = (_read(app / "requirements.txt") + "\n" + _read(app / "pyproject.toml") + "\n" + _read(app / "Pipfile")).lower()
    return {m.group(1) for m in re.finditer(r"^\s*['\"]?([a-z0-9][a-z0-9._-]*)", text, re.M)}


def _npm_deps(app: Path) -> set[str]:
    try:
        data = json.loads(_read(app / "package.json") or "{}")
    except json.JSONDecodeError:
        return set()
    return set(data.get("dependencies") or {}) | set(data.get("devDependencies") or {})


def _code(app: Path, suffixes: tuple[str, ...], limit: int = 400) -> str:
    out, n = [], 0
    for p in app.rglob("*"):
        if p.suffix in suffixes and "node_modules" not in p.parts and ".venv" not in p.parts:
            out.append(_read(p, 256 * 1024))
            n += 1
            if n >= limit:
                break
    return "\n".join(out)


def django_database(app: Path) -> tuple[str | None, Database]:
    """Engine and credentials from a Django settings file, when they're written as plain strings."""
    for settings in app.rglob("settings*.py"):
        text = _read(settings)
        m = re.search(r"DATABASES\s*=\s*\{(.{0,1500}?)\n\}", text, re.S)
        if not m:
            continue
        block = m.group(1)
        engine = re.search(r"['\"]ENGINE['\"]\s*:\s*['\"]([\w.]+)['\"]", block)
        kind = None
        if engine:
            e = engine.group(1)
            kind = "postgres" if "postgres" in e else "mysql" if "mysql" in e else None
        db = Database()
        for key, attr in (("NAME", "name"), ("USER", "user"), ("PASSWORD", "password")):
            if v := re.search(rf"['\"]{key}['\"]\s*:\s*['\"]([^'\"]*)['\"]", block):
                value = v.group(1)
                if attr == "password" or _NAME.match(value):
                    setattr(db, attr, value)
        return kind, db
    return None, Database()


def php_database(code: str) -> tuple[bool, Database]:
    """mysqli_connect / new mysqli / PDO('mysql:…') with literal credentials, e.g. ("localhost","root","","shop")."""
    db = Database()
    m = re.search(r"mysqli_connect\(\s*['\"][^'\"]*['\"]\s*,\s*['\"](\w*)['\"]\s*,\s*['\"]([^'\"]*)['\"]\s*(?:,\s*['\"](\w+)['\"])?", code)
    if not m:
        m2 = re.search(r"\$\w*db\w*\s*=\s*['\"](\w+)['\"]", code, re.I)  # $db = "onlineshop"; used as a variable
        user = re.search(r"\$\w*user\w*\s*=\s*['\"](\w+)['\"]", code, re.I)
        pw = re.search(r"\$\w*pass\w*\s*=\s*['\"]([^'\"]*)['\"]", code, re.I)
        if m2:
            db.name = m2.group(1)
        if user:
            db.user = user.group(1)
        if pw:
            db.password = pw.group(1)
    else:
        db.user, db.password = m.group(1) or None, m.group(2)
        if m.group(3):
            db.name = m.group(3)
    uses = bool(re.search(r"mysqli_connect|new\s+mysqli\b|mysql:host=|mysql_connect\(", code))
    return uses, db


def detect(app: Path) -> tuple[list[Service], dict[str, str]]:
    """(services to start, environment variables for the app)."""
    py, npm = _python_deps(app), _npm_deps(app)
    kinds: set[str] = set()
    for kind in PY_DRIVERS:
        if py & PY_DRIVERS[kind] or npm & NPM_DRIVERS[kind]:
            kinds.add(kind)
    db = Database()
    django_kind, django_db = django_database(app) if (app / "manage.py").exists() else (None, Database())
    if django_kind:
        kinds.add(django_kind)
        db = django_db
    if (app / "index.php").exists() or (app / "composer.json").exists():
        uses_mysql, php_db = php_database(_code(app, (".php",)))
        if uses_mysql:
            kinds.add("mysql")
            db = php_db
    if not kinds:
        return [], {}

    dumps = _dumps(app)
    services: list[Service] = []
    env: dict[str, str] = {}
    name = db.name if _NAME.match(db.name) else "app"
    if "postgres" in kinds:
        user = db.user if db.user and _NAME.match(db.user) else "postgres"
        services.append(Service(
            "postgres", POSTGRES_IMAGE, 5432,
            {"POSTGRES_USER": user, "POSTGRES_DB": name, "POSTGRES_HOST_AUTH_METHOD": "trust"},
            ["pg_isready", "-h", "127.0.0.1", "-U", user, "-d", name], "/var/run/postgresql", dumps,
        ))  # fmt: skip
        env.update({
            "DATABASE_URL": f"postgres://{user}@localhost:5432/{name}",
            "POSTGRES_HOST": "localhost", "POSTGRES_PORT": "5432", "POSTGRES_DB": name, "POSTGRES_USER": user, "POSTGRES_PASSWORD": "",
            "DB_HOST": "localhost", "DB_PORT": "5432", "DB_NAME": name, "DB_USER": user, "DB_PASSWORD": "",
        })  # fmt: skip
    if "mysql" in kinds:
        user = db.user if db.user and _NAME.match(db.user) else "root"
        # Time-zone tables take ~1 min to load on first start and apps rarely need them.
        base = {"MYSQL_DATABASE": name, "MYSQL_ROOT_HOST": "%", "MYSQL_INITDB_SKIP_TZINFO": "yes"}
        m_env = {"MYSQL_ALLOW_EMPTY_PASSWORD": "yes", **base}
        if user != "root":
            m_env |= {"MYSQL_USER": user, "MYSQL_PASSWORD": db.password or "agnoguard"}
        elif db.password:
            m_env = {"MYSQL_ROOT_PASSWORD": db.password, **base}
        password = m_env.get("MYSQL_PASSWORD") or m_env.get("MYSQL_ROOT_PASSWORD") or ""
        ping = ["mysqladmin", "ping", "-h", "127.0.0.1", "-uroot"] + ([f"-p{m_env['MYSQL_ROOT_PASSWORD']}"] if "MYSQL_ROOT_PASSWORD" in m_env else [])
        services.append(Service("mysql", MYSQL_IMAGE, 3306, m_env, ping, "/var/run/mysqld", dumps if "postgres" not in kinds else []))
        env.setdefault("DATABASE_URL", f"mysql://{user}:{password}@127.0.0.1:3306/{name}")
        for k, v in {"MYSQL_HOST": "127.0.0.1", "MYSQL_PORT": "3306", "MYSQL_DATABASE": name, "MYSQL_USER": user, "MYSQL_PASSWORD": password,
                     "DB_HOST": "127.0.0.1", "DB_PORT": "3306", "DB_NAME": name, "DB_USER": user, "DB_PASSWORD": password}.items():  # fmt: skip
            env.setdefault(k, v)
    if "mongo" in kinds:
        services.append(Service("mongo", MONGO_IMAGE, 27017, {}, ["mongosh", "--quiet", "--eval", "db.runCommand({ping:1}).ok"]))
        env.update({"MONGODB_URI": f"mongodb://localhost:27017/{name}", "MONGO_URL": f"mongodb://localhost:27017/{name}", "MONGO_URI": f"mongodb://localhost:27017/{name}"})
    if "redis" in kinds:
        services.append(Service("redis", REDIS_IMAGE, 6379, {}, ["redis-cli", "ping"]))
        env.update({"REDIS_URL": "redis://localhost:6379/0", "REDIS_HOST": "localhost", "REDIS_PORT": "6379"})
    return services, env


def _dumps(app: Path) -> list[Path]:
    """SQL dumps in the repo (e.g. database/shop.sql), loaded into the database on first start."""
    found, total = [], 0
    for p in sorted(app.rglob("*.sql")):
        if any(part in ("node_modules", ".venv", "venv", "migrations") for part in p.parts):
            continue
        size = p.stat().st_size
        if total + size > MAX_DUMP_BYTES or len(found) >= MAX_DUMPS:
            break
        found.append(p)
        total += size
    return found

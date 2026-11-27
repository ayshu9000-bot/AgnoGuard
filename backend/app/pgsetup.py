"""PostgreSQL on this PC, in Docker.

    uv run python -m app.pgsetup            set up (safe to run again), then copy the SQLite data once
    uv run python -m app.pgsetup --backup   write a backup to data/backups/

Setup: creates the `agnoguard-postgres` container (pinned image, data in the Docker volume
`agnoguard-pgdata`, port 127.0.0.1:5433 only, random password), writes AGNOGUARD_DATABASE_URL to
backend/.env, creates the tables (Alembic) and copies everything from the old SQLite file, which is
kept as it is. Stop the backend first. The password is never printed.
"""

import os
import secrets
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"
CONTAINER = "agnoguard-postgres"
VOLUME = "agnoguard-pgdata"
IMAGE = "postgres:16.6-alpine"  # same pin as the sandbox databases
PORT = 5433  # not 5432, so it never clashes with another PostgreSQL on this PC
USER = DB = "agnoguard"
KEY = "AGNOGUARD_DATABASE_URL"


def _docker():
    from .sandbox import docker

    ok, why = docker.status()
    if not ok:
        sys.exit(f"Docker is needed: {why}. Start Docker Desktop and run this again.")
    return docker


def _env_url() -> str | None:
    if not ENV_FILE.exists():
        return None
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if line.strip().startswith(f"{KEY}=") and line.split("=", 1)[1].strip():
            return line.split("=", 1)[1].strip()
    return None


def _write_env_url(url: str) -> None:
    """Replace or add the one line; every other line of backend/.env stays as it is."""
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    out, done = [], False
    for line in lines:
        if line.strip().startswith(f"{KEY}=") or line.strip().startswith(f"# {KEY}="):
            if not done:
                out.append(f"{KEY}={url}")
                done = True
            continue
        out.append(line)
    if not done:
        out += ["", "# PostgreSQL on this PC (Docker container agnoguard-postgres). Written by `python -m app.pgsetup`.", f"{KEY}={url}"]
    ENV_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")


def create_args(env_file: Path) -> list[str]:
    """`docker run` for the database: 127.0.0.1 only, data in a Docker volume, restarts with Docker."""
    return [
        "run", "--detach",
        "--name", CONTAINER,
        "--label", "agnoguard.platform=database",  # not a sandbox: sandbox cleanup never touches it
        "--restart", "unless-stopped",
        "--publish", f"127.0.0.1:{PORT}:5432",
        "--mount", f"type=volume,source={VOLUME},target=/var/lib/postgresql/data",
        "--env-file", str(env_file),
        "--memory", "1g", "--memory-swap", "1g",
        "--cpus", "2.0",
        "--pids-limit", "512",
        "--cap-drop", "ALL",
        "--cap-add", "CHOWN", "--cap-add", "SETUID", "--cap-add", "SETGID", "--cap-add", "DAC_OVERRIDE", "--cap-add", "FOWNER",
        "--security-opt", "no-new-privileges",
        IMAGE,
    ]  # fmt: skip


def _wait_ready(docker, timeout_s: float = 90) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if docker.run(["exec", CONTAINER, "pg_isready", "-U", USER, "-d", DB], timeout=15).returncode == 0:
            return
        time.sleep(1)
    sys.exit("PostgreSQL didn't become ready. See: docker logs agnoguard-postgres")


def ensure_container() -> None:
    docker = _docker()
    exists = docker.run(["container", "inspect", CONTAINER], timeout=30).returncode == 0
    if exists:
        if not _env_url():
            sys.exit(f"The container {CONTAINER} exists but backend/.env has no {KEY}. Restore the line, or remove the container and its volume to start over.")
        docker.run(["start", CONTAINER], timeout=60)
        print(f"Container {CONTAINER}: already there, running.")
    else:
        password = secrets.token_urlsafe(32)  # letters, digits, - and _: safe in a URL
        with tempfile.TemporaryDirectory(prefix="agnoguard-pg-") as tmp:
            env_file = Path(tmp) / "pg.env"
            env_file.write_text(f"POSTGRES_USER={USER}\nPOSTGRES_PASSWORD={password}\nPOSTGRES_DB={DB}\n", encoding="utf-8")
            docker.run(["volume", "create", "--label", "agnoguard.platform=database", VOLUME], timeout=60)
            out = docker.run(create_args(env_file), timeout=600)  # first time: downloads the image
        if out.returncode != 0:
            sys.exit(f"Couldn't create the database container: {out.stderr.strip()[-500:]}")
        _write_env_url(f"postgresql+psycopg://{USER}:{password}@127.0.0.1:{PORT}/{DB}")
        print(f"Container {CONTAINER}: created (data in Docker volume {VOLUME}, 127.0.0.1:{PORT}). URL written to backend/.env.")
    _wait_ready(docker)


def migrate_and_copy() -> None:
    """Runs in a fresh process so the app reads the new backend/.env."""
    from sqlalchemy import Integer, create_engine, func, inspect, select, text

    from . import models  # noqa: F401
    from .config import settings
    from .db import Base, engine, init_db, where

    if not settings.uses_postgres:
        sys.exit(f"{KEY} isn't set in backend/.env.")
    init_db()  # Alembic: create or update the tables
    print(f"Tables ready in {where()}.")

    sqlite_file = settings.data_dir / "agnoguard.db"
    if not sqlite_file.exists():
        print("No SQLite data to copy.")
        return
    with engine.connect() as conn:
        if conn.execute(select(func.count()).select_from(models.User.__table__)).scalar():
            print("PostgreSQL already has data: nothing copied (the SQLite file is left as it is).")
            return
    src = create_engine(f"sqlite:///{sqlite_file.as_posix()}")
    present = set(inspect(src).get_table_names())
    copied, shortened = {}, 0
    with src.connect() as s, engine.begin() as d:
        for table in Base.metadata.sorted_tables:  # parents before children
            if table.name not in present:
                continue
            cols = [c.name for c in table.columns if c.name in {x["name"] for x in inspect(src).get_columns(table.name)}]
            rows = [dict(r._mapping) for r in s.execute(select(*[table.c[c] for c in cols]))]
            for r in rows:
                for k, v in r.items():
                    if isinstance(v, datetime) and v.tzinfo is None:
                        r[k] = v.replace(tzinfo=UTC)  # SQLite stored UTC without the zone
                    col = table.c[k]
                    limit = getattr(col.type, "length", None)
                    if isinstance(v, str) and limit and len(v) > limit:  # SQLite never enforced lengths
                        r[k] = v[: limit - 1] + "…"
                        shortened += 1
            if rows:
                d.execute(table.insert(), rows)
            copied[table.name] = len(rows)
        for table in Base.metadata.sorted_tables:  # integer ids continue after the copied ones
            pk = list(table.primary_key.columns)
            if len(pk) == 1 and isinstance(pk[0].type, Integer):
                d.execute(text(f"SELECT setval(pg_get_serial_sequence('{table.name}', '{pk[0].name}'), COALESCE((SELECT MAX({pk[0].name}) FROM {table.name}), 0) + 1, false)"))
    total = sum(copied.values())
    print(f"Copied {total} rows from SQLite: " + ", ".join(f"{k} {v}" for k, v in copied.items() if v))
    if shortened:
        print(f"{shortened} text values were longer than their column and were shortened.")
    print(f"The SQLite file is kept as a backup: {sqlite_file}")


class BackupError(Exception):
    pass


def make_backup(folder: Path | None = None) -> Path:
    """One `pg_dump` (custom format) into data/backups. Raises BackupError; never exits the process."""
    from .sandbox import docker

    ok, why = docker.status()
    if not ok:
        raise BackupError(f"Docker is needed: {why}")
    folder = folder or BACKEND_DIR / "data" / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"agnoguard-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}.dump"
    try:
        with open(path, "wb") as fh:
            out = subprocess.run([docker._exe(), "exec", CONTAINER, "pg_dump", "-U", USER, "-d", DB, "--format", "custom"], stdout=fh, stderr=subprocess.PIPE, timeout=600, env=docker.env())
    except (OSError, subprocess.TimeoutExpired) as exc:
        path.unlink(missing_ok=True)
        raise BackupError(f"Backup failed: {exc}") from exc
    if out.returncode != 0 or path.stat().st_size == 0:
        path.unlink(missing_ok=True)
        raise BackupError(f"Backup failed: {out.stderr.decode('utf-8', 'replace')[-300:]}")
    return path


def backup() -> Path:
    try:
        path = make_backup()
    except BackupError as exc:
        sys.exit(str(exc))
    print(f"Backup written: {path} ({path.stat().st_size} bytes). How to restore: docs/database.md#backups")
    return path


def main(argv: list[str]) -> None:
    if "--backup" in argv:
        backup()
    elif "--migrate" in argv:
        migrate_and_copy()
    else:
        ensure_container()
        # A new process, so the settings are read from the updated backend/.env.
        sys.exit(subprocess.run([sys.executable, "-m", "app.pgsetup", "--migrate"], cwd=BACKEND_DIR, env={**os.environ}).returncode)


if __name__ == "__main__":
    main(sys.argv[1:])

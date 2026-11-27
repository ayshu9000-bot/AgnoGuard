# Database

AgnoGuard stores its data in **PostgreSQL 16, running in Docker on this PC**. Tests use a throwaway SQLite (or PostgreSQL) database, never the real one.

Code: `backend/app/db.py`, `backend/app/pgsetup.py`, `backend/migrations/` (Alembic).

## Where it runs

| What | Value |
|---|---|
| Container | `agnoguard-postgres`, image `postgres:16.6-alpine` (pinned) |
| Address | `127.0.0.1:5433`: this PC only (5433, so it never clashes with another PostgreSQL) |
| Data | Docker volume `agnoguard-pgdata` (inside Docker's disk on `D:\DockerData`) |
| Restarts | `--restart unless-stopped`: comes back with Docker Desktop. If it's stopped, the backend starts it on launch |
| Login | User and database `agnoguard`, random 43-character password |
| Connection | `AGNOGUARD_DATABASE_URL` in `backend/.env` (written by setup; never printed, never in logs; messages show only host, port and name) |
| Limits | 1 GB memory, `--cap-drop ALL` plus what the official entrypoint needs, `no-new-privileges`. Not labelled as a sandbox, so sandbox cleanup never touches it |

Files (uploads, evidence, reports, sandboxes) stay in `backend/data/` as before. Only the records moved.

## Set up (once)

Stop AgnoGuard first, with Docker Desktop running:

```powershell
cd backend
uv run python -m app.pgsetup
```

It creates the container, writes the URL to `backend/.env`, creates the tables and copies everything from the old SQLite file `backend/data/agnoguard.db`. Done on this PC on 2026-11-23: 762 rows, every table's count matched. The SQLite file is **kept** as a backup. Running it again is safe: it reuses the container and copies nothing if PostgreSQL already has data.

Without `AGNOGUARD_DATABASE_URL`, AgnoGuard uses SQLite as before.

## Migrations

Tables are managed with **Alembic** (`backend/migrations/versions/`). On start, the backend runs `upgrade head`, so new columns no longer need a fresh database.

When a model changes:

```powershell
cd backend
uv run alembic revision --autogenerate -m "what changed"
```

Read the generated file, then commit it. A test (`test_migrations_match_the_models`) fails if a model changed without a migration.

| Version | Adds |
|---|---|
| 0001 | The first schema |
| 0002 | Assessment workflow |
| 0003 | Agent platform: `agent_configs`, `agent_runs`, `agent_tool_calls`, `agent_eval_metrics` |
| 0004 | One run per idempotency key, person and agent (`uq_agent_run_idempotency`) |
| 0005 | One global configuration per agent (`uq_agent_config_global`, a partial unique index). If an older database already has two global rows for one agent, the newest is kept |

0003 to 0005 only add tables and constraints: no existing table is changed and no existing record is touched. This was checked on a copy of a real database at 0002 (every existing table byte-identical afterwards) and in `tests/test_agent_migrations.py` (upgrade from 0002 with records, constraints, links, cascade, downgrade and upgrade again).

**Starting a second backend for testing:** give it its own `AGNOGUARD_DATABASE_URL` as an explicit `sqlite:///...` file URL and its own `AGNOGUARD_DATA_DIR`. Do **not** set the URL to an empty string in PowerShell: Windows deletes a variable set to empty, the backend then reads the real database from `backend/.env`, and runs its migrations. Check `settings.uses_postgres` is `False` before launching.

## Backups

**Automatic:** while AgnoGuard runs, a backup is made when the newest is over 24 hours old (checked every 30 s). The last **7** are kept; only AgnoGuard's own `agnoguard-*.dump` files are ever deleted. A failed backup is retried after an hour and recorded in the audit log (`backup.failed`).

**By hand**, e.g. before a big change:

```powershell
cd backend
uv run python -m app.pgsetup --backup
```

Writes `backend/data/backups/agnoguard-<UTC time>.dump` (`pg_dump` custom format). Restore (stop AgnoGuard first; this **replaces** the current data):

```powershell
docker cp backend\data\backups\<file>.dump agnoguard-postgres:/tmp/restore.dump
docker exec agnoguard-postgres pg_restore -U agnoguard -d agnoguard --clean --if-exists /tmp/restore.dump
docker exec agnoguard-postgres rm /tmp/restore.dump
```

Verified 2026-11-23: a backup restored into a scratch database had every row.

## Tests

Tests never touch the real database: by default they use SQLite in a temporary folder. To run the whole suite on PostgreSQL, point `AGNOGUARD_TEST_POSTGRES_URL` at a server you own; each run creates `agnoguard_test_<random>` and drops it afterwards:

```powershell
$env:AGNOGUARD_TEST_POSTGRES_URL = "postgresql+psycopg://test:test@127.0.0.1:5434/postgres"
uv run pytest
```

Some tests only run on PostgreSQL (`test_migrations_match_the_models`, the whole of `test_agent_migrations.py`): they are **skipped on SQLite**, so run the suite on PostgreSQL before a release. The tests write temporary folders under `%TEMP%`; if that drive is nearly full, point `TEMP` and `TMP` at another one first (a full drive makes tests fail with "No space left on device").

## Troubleshooting

| You see | Do |
|---|---|
| Backend won't start: "Can't reach the database (PostgreSQL 127.0.0.1:5433/agnoguard). Start Docker Desktop…" | Start Docker Desktop, then start AgnoGuard again |
| "The container agnoguard-postgres exists but backend/.env has no AGNOGUARD_DATABASE_URL" | The `.env` line was removed. Put it back, or remove the container **and** the volume to start over (this deletes the data) |
| Want SQLite back | Remove `AGNOGUARD_DATABASE_URL` from `backend/.env`. The old SQLite file has the data as of the move only |

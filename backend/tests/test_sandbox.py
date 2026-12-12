"""Sandbox: build recipes, Docker arguments, and the full lifecycle.

The lifecycle test replaces only the Docker CLI calls with fakes and points the "container"
at a real local HTTP app, so everything else (jobs, health check, targets, Schemathesis) is real.
A real-Docker test runs when Docker is available: pytest -m docker
"""

import json
import time
from pathlib import Path

import pytest

from app.config import settings
from app.sandbox import docker
from app.sandbox import service as sandbox
from app.sandbox.recipe import Unsupported, plan
from app.testing.adapters.base import ProcessResult

from .conftest import make_zip, wait_ready, wait_run


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


# ── Recipes ──────────────────────────────────────────────────────────────────
def test_repo_dockerfile_is_used_with_its_ports(tmp: Path):
    write(tmp, {"Dockerfile": "FROM nginx\nEXPOSE 8081/tcp 9000\n"})
    r = plan(tmp, {})
    assert r.kind == "dockerfile" and r.dockerfile is None
    assert r.ports[:2] == [8081, 9000]
    assert len(r.ports) <= 8


def test_node_start_script(tmp: Path):
    write(tmp, {"package.json": json.dumps({"scripts": {"start": "node server.js", "build": "tsc"}}), "package-lock.json": "{}"})
    r = plan(tmp, {})
    assert r.kind == "node" and r.ports[0] == 3000
    assert "FROM node:22.14.0-alpine" in r.dockerfile
    assert "npm ci" in r.dockerfile and "npm run build" in r.dockerfile
    assert "USER node" in r.dockerfile and 'CMD ["npm", "start"]' in r.dockerfile


def test_vite_dev_server(tmp: Path):
    write(tmp, {"package.json": json.dumps({"scripts": {"dev": "vite"}, "devDependencies": {"vite": "5"}})})
    assert '"--host", "0.0.0.0"' in plan(tmp, {}).dockerfile


def test_node_without_start_is_unsupported(tmp: Path):
    write(tmp, {"package.json": json.dumps({"scripts": {"test": "jest"}})})
    with pytest.raises(Unsupported, match="No start script"):
        plan(tmp, {})


def test_fastapi_uses_uvicorn(tmp: Path):
    write(tmp, {"requirements.txt": "fastapi\n", "api/main.py": "app = FastAPI()"})
    r = plan(tmp, {"startCommands": [{"command": "uvicorn api.main:app", "source": "api/main.py"}], "dependencies": {"python": ["fastapi"]}})
    assert r.kind == "python" and r.ports[0] == 8000
    assert '"uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"' in r.dockerfile
    assert "pip install --no-cache-dir uvicorn" in r.dockerfile  # not in requirements, added
    assert "USER app" in r.dockerfile


def test_bad_start_command_is_not_trusted(tmp: Path):
    write(tmp, {"requirements.txt": "fastapi\n"})
    with pytest.raises(Unsupported):
        plan(tmp, {"startCommands": [{"command": "uvicorn x:app;curl evil", "source": "x.py"}]})


def test_django(tmp: Path):
    write(tmp, {"manage.py": "", "requirements.txt": "django\n"})
    assert "runserver" in plan(tmp, {}).dockerfile


@pytest.mark.parametrize(
    ("files", "discovery", "message"),
    [
        ({"docker-compose.yml": "services: {}"}, {"containerFiles": ["docker-compose.yml"]}, "Compose"),
        ({"README.md": "hi"}, {"applicationType": "library"}, "No web server found"),
        ({"bank/app.py": "import tkinter as tk\nroot = tk.Tk()\n"}, {}, "Desktop app"),
        ({"tool.py": "import requests\nprint(requests.get('x'))\n"}, {}, "No web server found in the Python code"),
        ({"main.go": "package main"}, {"applicationType": "backend-api"}, "Can't tell"),
    ],
)
def test_unsupported_apps_say_why(tmp: Path, files, discovery, message):
    write(tmp, files)
    with pytest.raises(Unsupported, match=message):
        plan(tmp, discovery)


FLASK_IN_SUBFOLDER = {
    ".gitignore": "__pycache__/\n",
    "Stress Management Chatbot/app.py": (
        "import google.generativeai as genai\nimport os\nfrom dotenv import load_dotenv\n"
        "from flask import Flask, request, jsonify, render_template\nfrom flask_cors import CORS\n\n"
        "app = Flask(__name__)\nCORS(app)\n\n@app.route('/')\ndef home():\n    return render_template('index.html')\n"
    ),
    "Stress Management Chatbot/templates/index.html": "<html><body>Hi</body></html>",
}


def test_flask_app_in_a_subfolder_without_requirements(tmp: Path):
    """The shape of a real repo that used to fail with "Can't tell how to start this app"."""
    write(tmp, FLASK_IN_SUBFOLDER)
    r = plan(tmp, {})
    assert r.kind == "python" and r.subdir == "Stress Management Chatbot"
    assert '"flask", "--app", "app:app", "run", "--host", "0.0.0.0", "--port", "8000"' in r.dockerfile
    # Packages taken from imports, mapped to their pip names; stdlib and local modules left out.
    assert "RUN pip install --no-cache-dir flask flask-cors google-generativeai python-dotenv\n" in r.dockerfile
    assert "os" not in r.dockerfile.split("pip install")[1].split("\n")[0].split()
    assert "App found in 'Stress Management Chatbot'" in r.note and "from imports" in r.note


def test_app_root_prefers_backend_when_several(tmp: Path):
    write(tmp, {"frontend/package.json": json.dumps({"scripts": {"start": "x"}}), "backend/requirements.txt": "flask\n",
                "backend/app.py": "from flask import Flask\napp = Flask(__name__)\n"})  # fmt: skip
    recipe = plan(tmp, {})  # both run: the frontend is what a visitor opens, the backend its companion
    assert recipe.subdir == "frontend" and recipe.companion.subdir == "backend"


def test_static_site(tmp: Path):
    write(tmp, {"site/index.html": "<html></html>", "site/style.css": "body{}"})
    r = plan(tmp, {})
    assert r.kind == "static" and r.subdir == "site" and "http.server" in r.dockerfile


def test_requirements_from_git_get_git_installed(tmp: Path):
    """A real repo failed with "Cannot find command 'git'" for a git+https requirement."""
    write(tmp, {"manage.py": "", "requirements.txt": "django\n-e git+https://github.com/a/b.git@657b7d#egg=b\nmysqlclient==2.2\n"})
    r = plan(tmp, {})
    assert "apt-get install -y --no-install-recommends build-essential default-libmysqlclient-dev git pkg-config" in r.dockerfile
    write(tmp, {"requirements.txt": "django\npsycopg2-binary\n"})
    assert "apt-get" not in plan(tmp, {}).dockerfile


@pytest.mark.parametrize(
    ("files", "image", "note"),
    [
        ({"runtime.txt": "python-3.9.18"}, "python:3.9.21-slim", "Python 3.9 (runtime.txt)"),
        ({".python-version": "3.10.4\n"}, "python:3.10.16-slim", "Python 3.10 (.python-version)"),
        ({"pyproject.toml": '[project]\nname="x"\nrequires-python = ">=3.8,<3.11"\n'}, "python:3.10.16-slim", "Python 3.10 (pyproject.toml)"),
        ({"Pipfile": '[requires]\npython_version = "3.11"\n'}, "python:3.11.11-slim", "Python 3.11 (Pipfile)"),
        ({}, "python:3.12.8-slim", None),
    ],
)
def test_python_version_from_the_project(tmp: Path, files, image, note):
    write(tmp, {"requirements.txt": "flask\n", "app.py": "from flask import Flask\napp = Flask(__name__)\n", **files})
    r = plan(tmp, {})
    assert r.dockerfile.startswith(f"FROM {image}\n")
    assert (r.note or None) == note


def test_python_2_is_refused_clearly(tmp: Path):
    write(tmp, {"runtime.txt": "python-2.7.18", "manage.py": "", "requirements.txt": "django==1.8\n"})
    with pytest.raises(Unsupported, match="Python 2"):
        plan(tmp, {})


def test_compatibility_mode(tmp: Path):
    write(tmp, {"manage.py": "", "requirements.txt": "anyjson==0.3.3\n"})
    r = plan(tmp, {}, legacy=True)
    assert r.dockerfile.startswith("FROM python:3.8.20-slim\n")
    assert '"setuptools<58"' in r.dockerfile and "PIP_NO_BUILD_ISOLATION=1" in r.dockerfile
    assert r.note == "Python 3.8 (compatibility mode)"


@pytest.mark.parametrize(
    ("files", "image"),
    [
        ({".nvmrc": "18\n"}, "node:18.20.5-alpine"),
        ({".nvmrc": "lts/gallium"}, "node:16.20.2-alpine"),
        ({".node-version": "v20.11.0"}, "node:20.18.1-alpine"),
        ({"engines": {"node": "^14.17.0"}}, "node:14.21.3-alpine"),
        ({"engines": {"node": ">=16"}}, "node:22.14.0-alpine"),
        ({"engines": {"node": "15.x"}}, "node:16.20.2-alpine"),  # nearest supported, not lower
        ({}, "node:22.14.0-alpine"),
    ],
)
def test_node_version_from_the_project(tmp: Path, files, image):
    pkg = {"scripts": {"start": "node s.js"}}
    if "engines" in files:
        pkg["engines"] = files.pop("engines")
    write(tmp, {"package.json": json.dumps(pkg), **files})
    assert plan(tmp, {}).dockerfile.startswith(f"FROM {image}\n")


def test_plain_php_site(tmp: Path):
    write(tmp, {"shop-main/index.php": "<?php echo 'shop'; ?>", "shop-main/css/a.css": "x"})
    r = plan(tmp, {})
    assert r.kind == "php" and r.subdir == "shop-main" and r.ports[0] == 80
    assert r.dockerfile.startswith("FROM php:8.3.14-apache") and "mysqli" in r.dockerfile
    assert "no database" in r.note and r.services == []


def test_php_shop_gets_mysql_with_its_own_credentials_and_dump(tmp: Path):
    """The real online-shopping-system: mysqli to localhost as root with no password, database/onlineshop.sql."""
    write(tmp, {
        "shop/index.php": "<?php include 'db.php'; ?>",
        "shop/db.php": '<?php\n$servername = "localhost";\n$username = "root";\n$password = "";\n$db = "onlineshop";\n$con = mysqli_connect($servername, $username, $password,$db);\n',
        "shop/database/onlineshop.sql": "CREATE TABLE products (id int);\n",
    })  # fmt: skip
    r = plan(tmp, {})
    assert [s.kind for s in r.services] == ["mysql"]
    mysql = r.services[0]
    assert mysql.image == "mysql:8.4.3" and mysql.socket_dir == "/var/run/mysqld"
    assert mysql.env == {"MYSQL_ALLOW_EMPTY_PASSWORD": "yes", "MYSQL_DATABASE": "onlineshop", "MYSQL_ROOT_HOST": "%", "MYSQL_INITDB_SKIP_TZINFO": "yes"}
    assert [d.name for d in mysql.dumps] == ["onlineshop.sql"]
    assert "mysqli.default_socket=/var/run/mysqld/mysqld.sock" in r.dockerfile  # "localhost" reaches the shared socket
    assert r.note == "App found in 'shop' · MySQL started · PHP on Apache"


def test_django_postgres_from_settings(tmp: Path):
    write(tmp, {
        "manage.py": "", "requirements.txt": "Django==2.2.28\npsycopg2==2.8\nredis\n",
        "shop/settings.py": "DATABASES = {\n    'default': {\n        'ENGINE': 'django.db.backends.postgresql_psycopg2',\n"
                            "        'NAME': 'eshop',\n        'USER': 'william',\n        'PASSWORD': 'pw',\n        'HOST': 'localhost',\n    }\n}\n",
    })  # fmt: skip
    r = plan(tmp, {})
    kinds = {s.kind: s for s in r.services}
    assert set(kinds) == {"postgres", "redis"}
    assert kinds["postgres"].env == {"POSTGRES_USER": "william", "POSTGRES_DB": "eshop", "POSTGRES_HOST_AUTH_METHOD": "trust"}
    assert r.service_env["DATABASE_URL"] == "postgres://william@localhost:5432/eshop"
    assert r.service_env["REDIS_URL"] == "redis://localhost:6379/0"
    assert "manage.py migrate --noinput" in r.dockerfile
    assert "build-essential libpq-dev" in r.dockerfile  # psycopg2 source build


def test_laravel_is_reported_not_guessed(tmp: Path):
    write(tmp, {"artisan": "#!/usr/bin/env php", "composer.json": "{}", "public/index.php": "<?php"})
    with pytest.raises(Unsupported, match="Laravel"):
        plan(tmp, {})


def test_streamlit(tmp: Path):
    write(tmp, {"requirements.txt": "streamlit\n", "dashboard.py": "import streamlit as st\nst.title('x')\n"})
    r = plan(tmp, {})
    assert '"streamlit", "run", "dashboard.py", "--server.port", "8000"' in r.dockerfile


# ── Docker arguments ─────────────────────────────────────────────────────────
def test_run_args_enforce_limits():
    args = docker.run_args("agnoguard/prd_x:latest", "agnoguard-prd_x", "prd_x", [3000, 8000], {"PORT": "3000"})
    joined = " ".join(args)
    for flag in ("--memory 1g", "--cpus 1.0", "--pids-limit 256", "--cap-drop ALL", "--security-opt no-new-privileges", "--restart no"):
        assert flag in joined, flag
    assert args.count("--publish") == 2 and "127.0.0.1::3000" in args
    for forbidden in ("--privileged", "--volume", "-v", "--mount", "--network", "host", "docker.sock", "--cap-add SYS_ADMIN"):
        assert forbidden not in args, forbidden
    assert args[-1] == "agnoguard/prd_x:latest"
    assert f"agnoguard.instance={docker.INSTANCE}" in args  # cleanup only ever touches this instance's containers


def test_no_internet_args():
    """The app (or its first database) joins the internal network under the alias 'app' and
    publishes nothing; the relay alone publishes, on 127.0.0.1, and is locked down."""
    app = docker.run_args("img", "agnoguard-prd_x", "prd_x", [3000], {}, network="agnoguard-prd_x-net")
    assert "--publish" not in app
    assert app[app.index("--network") + 1] == "agnoguard-prd_x-net" and app[app.index("--network-alias") + 1] == "app"
    db = docker.service_args("redis", "r", "prd_x", [3000], {}, {}, None, "agnoguard-prd_x-net")
    assert "--publish" not in db and "agnoguard-prd_x-net" in db
    joined = docker.run_args("img", "a", "prd_x", [3000], {}, network_of="r", network="agnoguard-prd_x-net")
    assert joined[joined.index("--network") + 1] == "container:r"  # shares the database's (internal) network

    relay = docker.relay_args("agnoguard-prd_x-relay", "prd_x", [3000, 8000])
    joined_relay = " ".join(relay)
    for flag in ("--user 65534:65534", "--cap-drop ALL", "--security-opt no-new-privileges", "--read-only", "--memory 64m"):
        assert flag in joined_relay, flag
    assert relay.count("--publish") == 2 and "127.0.0.1::3000" in relay and "127.0.0.1::8000" in relay
    assert "--mount" not in relay and "--volume" not in relay and "--privileged" not in relay
    assert docker.RELAY_IMAGE in relay and "@sha256:" in docker.RELAY_IMAGE  # pinned by digest
    assert relay[-1] == "socat TCP-LISTEN:3000,fork,reuseaddr TCP:app:3000 & socat TCP-LISTEN:8000,fork,reuseaddr TCP:app:8000 & wait"
    assert settings.sandbox_internet is False  # blocked unless turned on in .env


# ── Lifecycle through the API ────────────────────────────────────────────────
PY_APP = {
    "svc/requirements.txt": "fastapi\nuvicorn\n",
    "svc/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
}


def _register(client, files=PY_APP, checks="api"):
    r = client.post(
        "/api/v1/products/zip",
        files={"file": ("svc.zip", make_zip(files), "application/zip")},
        data={"name": "svc", "checks": checks, "ownerEmail": "owner@example.com"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_without_docker_sandbox_is_blocked_not_faked(client, monkeypatch):
    monkeypatch.setattr(docker, "status", lambda: (False, "Docker not installed"))
    pid = _register(client)
    product = wait_ready(client, pid)
    assert product["sandbox"] == {**product["sandbox"], "available": False, "status": "none", "detail": "Docker not installed"}
    steps = {s["key"]: (s["status"], s["detail"]) for s in product["assessment"]["steps"]}
    assert steps["build"] == ("blocked", "Docker not installed")
    r = client.post(f"/api/v1/products/{pid}/sandbox")
    assert r.status_code == 409 and r.json()["detail"] == "Docker not installed"
    client.delete(f"/api/v1/products/{pid}")


@pytest.fixture
def fake_docker(monkeypatch, buggy_url):
    """Fake only the Docker CLI. The 'container' is a real local app (the buggy test API)."""
    port = int(buggy_url.rsplit(":", 1)[1])
    class Calls(list):
        state: dict

    calls: Calls = Calls()
    state: dict = {"running": False}

    class Done:
        def __init__(self, rc=0, out="", err=""):
            self.returncode, self.stdout, self.stderr = rc, out, err

    def fake_run(args, timeout=60):
        calls.append(args)
        if args[0] == "run":
            state["running"] = True
        if args[0] == "rm":
            state["running"] = False
        return Done()

    def fake_build(cmd, cwd, log_path, timeout_s, should_cancel, env=None):
        calls.append(cmd[1:])
        Path(log_path).write_text("Step 1/6 : FROM python\nAuthorization: Bearer abcdefghijklmnop\n", encoding="utf-8")
        deadline = time.time() + state.get("build_seconds", 0)
        while time.time() < deadline:  # a slow build that honours cancellation, like run_process
            if should_cancel():
                return ProcessResult(None, False, True, 0.1)
            time.sleep(0.1)
        return ProcessResult(0, False, False, 0.1)

    calls.state = state  # type: ignore[attr-defined]
    monkeypatch.setattr(settings, "sandbox_autostart", True)
    monkeypatch.setattr(docker, "status", lambda: (True, "Docker 27.0"))
    monkeypatch.setattr(docker, "cli", lambda: "docker")
    monkeypatch.setattr(docker, "run", fake_run)
    monkeypatch.setattr(docker, "published_ports", lambda c: {8000: port})
    monkeypatch.setattr(docker, "is_running", lambda c: state["running"])
    monkeypatch.setattr(docker, "logs", lambda c, tail=300: "INFO started\n")
    monkeypatch.setattr(sandbox, "run_process", fake_build)
    return calls


def _wait_sandbox(client, pid, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        p = client.get(f"/api/v1/products/{pid}").json()
        if p["sandbox"]["status"] in ("running", "failed", "stopped"):
            return p
        time.sleep(0.2)
    raise AssertionError("sandbox did not settle")


def test_sandbox_lifecycle_and_api_test_against_it(client, fake_docker, buggy_url):
    pid = _register(client)
    wait_ready(client, pid)
    product = _wait_sandbox(client, pid)  # started automatically: the assessment needs a running app

    sb = product["sandbox"]
    assert sb["status"] == "running", sb
    assert sb["recipe"] == "python" and sb["url"] == buggy_url and sb["expiresAt"]
    steps = {s["key"]: s["status"] for s in product["assessment"]["steps"]}
    assert steps["build"] == "done"
    assert {c["key"]: c["status"] for c in product["assessment"]["checks"]}["api"] == "ready"

    build = next(c for c in fake_docker if c[0] == "build")
    assert build[build.index("--tag") + 1] == f"agnoguard/{pid}:latest"
    dockerfile = Path(build[build.index("--file") + 1])
    assert dockerfile.read_text().startswith("FROM python:3.12.8-slim")
    assert dockerfile.with_name("Dockerfile.dockerignore").exists()  # outside the product source
    run = next(c for c in fake_docker if c[0] == "run")
    assert "--cap-drop" in run and "--publish" not in run  # no internet: the app publishes nothing ...
    assert run[run.index("--network") + 1] == f"agnoguard-{pid}-net"
    assert any(c[:2] == ["network", "create"] and "--internal" in c for c in fake_docker)
    relay = next(c for c in fake_docker if c[0] == "run" and "--entrypoint" in c)  # ... the relay does
    assert "127.0.0.1::8000" in relay and ["network", "connect", f"agnoguard-{pid}-net", f"agnoguard-{pid}-relay"] in fake_docker

    logs = client.get(f"/api/v1/products/{pid}/sandbox/logs")
    assert logs.headers["x-content-type-options"] == "nosniff"
    assert "Step 1/6" in logs.text and "abcdefghijklmnop" not in logs.text  # redacted

    # The live view: what the backend did, step by step, plus the log. Secrets are redacted here too.
    act = client.get(f"/api/v1/products/{pid}/sandbox/activity")
    assert act.status_code == 200 and act.headers["cache-control"] == "no-store"
    body = act.json()
    texts = [s["text"] for s in body["steps"]]
    assert texts[0] == "Queued" and "Recipe: python" in texts and "Image built" in texts and "Waiting for the app to answer" in texts
    assert body["status"] == "running" and body["recipe"] == "python" and all(s["at"] for s in body["steps"])
    assert "Step 1/6" in body["log"] and "abcdefghijklmnop" not in body["log"]

    # The API test runs against the sandbox URL, read-only by default.
    r = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "api", "options": {"maxSeconds": 10, "seed": 7}})
    assert r.status_code == 201, r.text
    assert r.json()["targetUrl"] == buggy_url
    done = wait_run(client, r.json()["id"])
    assert done["status"] in ("completed", "blocked"), done

    stopped = client.delete(f"/api/v1/products/{pid}/sandbox").json()
    assert stopped["sandbox"]["status"] == "stopped" and stopped["sandbox"]["url"] is None
    assert any(c[:2] == ["rm", "--force"] for c in fake_docker)
    r = client.post(f"/api/v1/products/{pid}/test-runs", json={"capability": "api", "options": {}})
    assert r.status_code == 409  # no target once stopped

    assert client.delete(f"/api/v1/products/{pid}").status_code == 204
    assert any(c[:2] == ["rmi", "--force"] for c in fake_docker)


def test_unsupported_app_fails_with_reason(client, fake_docker, monkeypatch):
    monkeypatch.setattr(settings, "sandbox_autostart", False)
    express = {"svc/package.json": json.dumps({"dependencies": {"express": "4"}, "scripts": {"test": "jest"}}), "svc/index.js": "x"}
    pid = _register(client, express, checks="api")
    wait_ready(client, pid)
    r = client.post(f"/api/v1/products/{pid}/sandbox")
    assert r.status_code == 200, r.text
    product = _wait_sandbox(client, pid)
    assert product["sandbox"]["status"] == "failed" and product["sandbox"]["needed"] is True
    assert product["sandbox"]["detail"] == "No start script in package.json"
    assert {s["key"]: s["status"] for s in product["assessment"]["steps"]}["build"] == "failed"
    assert not any(c[0] == "build" for c in fake_docker)  # nothing was built or run
    client.delete(f"/api/v1/products/{pid}")


def test_desktop_app_needs_no_sandbox(client, fake_docker):
    pid = _register(client, {"bank/banking_app.py": "import tkinter as tk\nroot = tk.Tk()\n"}, checks="ui,api,performance")
    product = wait_ready(client, pid)
    time.sleep(0.5)
    product = client.get(f"/api/v1/products/{pid}").json()
    assert product["productType"] == "Desktop app"
    assert product["sandbox"] == {**product["sandbox"], "needed": False, "status": "none"}
    assert "Desktop app" in product["sandbox"]["detail"]
    steps = {s["key"]: (s["status"], s["detail"]) for s in product["assessment"]["steps"]}
    assert steps["build"] == ("skipped", "Not needed") and steps["test"] == ("skipped", "Nothing applies")
    assert {c["status"] for c in product["assessment"]["checks"]} == {"skipped"}
    assert not any(c[0] == "build" for c in fake_docker)  # not auto-started
    client.delete(f"/api/v1/products/{pid}")


def test_old_python_project_is_retried_in_compatibility_mode(client, fake_docker, monkeypatch):
    builds: list[str] = []

    def build(cmd, cwd, log_path, timeout_s, should_cancel, env=None):
        dockerfile = Path(cmd[cmd.index("--file") + 1]).read_text()
        builds.append(dockerfile.splitlines()[0])
        if "setuptools<58" not in dockerfile:
            log_path.write_text("error in anyjson setup command: use_2to3 is invalid.\n", encoding="utf-8")
            return ProcessResult(1, False, False, 0.1)
        log_path.write_text("Successfully installed anyjson-0.3.3\n", encoding="utf-8")
        return ProcessResult(0, False, False, 0.1)

    monkeypatch.setattr(sandbox, "run_process", build)
    pid = _register(client)
    wait_ready(client, pid)
    product = _wait_sandbox(client, pid)
    assert builds == ["FROM python:3.12.8-slim", "FROM python:3.8.20-slim"]
    assert product["sandbox"]["status"] == "running"
    assert "compatibility mode" in product["sandbox"]["detail"]
    assert "use_2to3" in (settings.sandbox_dir / pid / "build-first-try.log").read_text()  # first log kept
    client.delete(f"/api/v1/products/{pid}")


def test_deleting_product_mid_build_cancels_cleanly(client, fake_docker):
    fake_docker.state["build_seconds"] = 10
    pid = _register(client)
    wait_ready(client, pid)
    deadline = time.time() + 10
    while client.get(f"/api/v1/products/{pid}").json()["sandbox"]["status"] != "building" and time.time() < deadline:
        time.sleep(0.1)
    started = time.time()
    assert client.delete(f"/api/v1/products/{pid}").status_code == 204
    # The build notices within a second or two, never starts a container, and the job ends without crashing.
    time.sleep(2.5)
    assert not any(c[0] == "run" for c in fake_docker)
    assert time.time() - started < 8
    from app.db import SessionLocal
    from app.models import Job

    with SessionLocal() as db:
        assert db.query(Job).filter(Job.product_id == pid).count() == 0


def test_expired_sandbox_is_stopped(client, fake_docker):
    pid = _register(client)
    wait_ready(client, pid)
    assert _wait_sandbox(client, pid)["sandbox"]["status"] == "running"
    from app.db import SessionLocal
    from app.models import Sandbox, utcnow

    with SessionLocal() as db:
        db.get(Sandbox, pid).expires_at = utcnow()
        db.commit()
    sandbox._expire_once()
    sb = client.get(f"/api/v1/products/{pid}").json()["sandbox"]
    assert sb["status"] == "stopped" and sb["detail"] == "Stopped after time limit"
    client.delete(f"/api/v1/products/{pid}")


# ── Real Docker ──────────────────────────────────────────────────────────────
@pytest.mark.docker
def test_real_docker_build_and_run(client, monkeypatch):
    monkeypatch.setattr(settings, "sandbox_autostart", True)
    docker.reset_status_cache()
    if not docker.status()[0]:
        pytest.skip("Docker is not available")
    files = {
        "app/requirements.txt": "fastapi==0.115.0\nuvicorn==0.32.0\n",
        "app/main.py": "from fastapi import FastAPI\napp = FastAPI()\n\n@app.get('/items/{item_id}')\ndef item(item_id: int):\n    return {'id': item_id}\n",
    }
    pid = _register(client, files)
    wait_ready(client, pid)
    product = _wait_sandbox(client, pid, timeout=600)
    assert product["sandbox"]["status"] == "running", client.get(f"/api/v1/products/{pid}/sandbox/logs").text
    import httpx

    assert httpx.get(product["sandbox"]["url"] + "/openapi.json", timeout=5).status_code == 200
    client.delete(f"/api/v1/products/{pid}/sandbox")
    client.delete(f"/api/v1/products/{pid}")


@pytest.mark.docker
def test_real_docker_flask_in_subfolder_without_requirements(client, monkeypatch):
    monkeypatch.setattr(settings, "sandbox_autostart", True)
    docker.reset_status_cache()
    if not docker.status()[0]:
        pytest.skip("Docker is not available")
    files = {k: v for k, v in FLASK_IN_SUBFOLDER.items()}
    files["Stress Management Chatbot/app.py"] = files["Stress Management Chatbot/app.py"].replace("import google.generativeai as genai\n", "")
    pid = _register(client, files, checks="ui,api,performance")
    product = wait_ready(client, pid)
    assert product["productType"] == "Full-stack app"  # Flask + HTML templates
    product = _wait_sandbox(client, pid, timeout=600)
    assert product["sandbox"]["status"] == "running", client.get(f"/api/v1/products/{pid}/sandbox/logs").text
    assert "Stress Management Chatbot" in product["sandbox"]["detail"]
    import httpx

    assert "Hi" in httpx.get(product["sandbox"]["url"] + "/", timeout=5).text
    client.delete(f"/api/v1/products/{pid}/sandbox")
    client.delete(f"/api/v1/products/{pid}")


PROBE_APP = {
    "app/requirements.txt": "fastapi==0.115.0\nuvicorn==0.32.0\nredis==5.2.1\n",
    "app/main.py": (
        "import socket\n"
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n\n"
        "def reach(host, port):\n"
        "    try:\n"
        "        socket.create_connection((host, port), timeout=3).close()\n"
        "        return 'open'\n"
        "    except OSError as exc:\n"
        "        return type(exc).__name__\n\n"
        "@app.get('/probe')\n"
        "def probe():\n"
        "    return {'internetIp': reach('1.1.1.1', 443), 'internetName': reach('example.com', 443), 'database': reach('127.0.0.1', 6379)}\n"
    ),
}


@pytest.mark.docker
def test_real_sandbox_has_no_internet_but_reaches_its_database(client, monkeypatch):
    """Real Docker: the app is built (with internet), then runs on an internal network with Redis.
    Outside addresses and names fail; its database and AgnoGuard's tools still reach it."""
    monkeypatch.setattr(settings, "sandbox_autostart", True)
    docker.reset_status_cache()
    if not docker.status()[0]:
        pytest.skip("Docker is not available")
    pid = _register(client, PROBE_APP)
    wait_ready(client, pid)
    product = _wait_sandbox(client, pid, timeout=900)
    assert product["sandbox"]["status"] == "running", client.get(f"/api/v1/products/{pid}/sandbox/logs").text
    import httpx

    probe = httpx.get(product["sandbox"]["url"] + "/probe", timeout=30).json()
    assert probe["database"] == "open", probe
    assert probe["internetIp"] != "open" and probe["internetName"] != "open", probe
    names = docker.sandbox_containers(pid)
    assert sandbox.relay_name(pid) in names
    net = docker.run(["network", "inspect", docker.network_name(pid), "--format", "{{.Internal}}"])
    assert net.stdout.strip() == "true"
    client.delete(f"/api/v1/products/{pid}/sandbox")
    assert docker.run(["network", "inspect", docker.network_name(pid)]).returncode != 0  # removed with the sandbox
    client.delete(f"/api/v1/products/{pid}")


PY_APP_REDIS = {**PY_APP, "svc/requirements.txt": "fastapi\nuvicorn\nredis\n"}


def _wrap_run(monkeypatch, react):
    """Let `react(args, timeout)` answer some Docker commands; the rest go to fake_docker."""
    inner = docker.run

    def run(args, timeout=60):
        out = react(args, timeout)
        return out if out is not None else inner(args, timeout)

    monkeypatch.setattr(docker, "run", run)


class _Done:
    def __init__(self, rc=0, err=""):
        self.returncode, self.stdout, self.stderr = rc, "", err


def test_missing_database_image_is_downloaded_with_the_build_time_limit(client, fake_docker, monkeypatch):
    pulls: list = []

    def react(args, timeout):
        if args[:2] == ["image", "inspect"]:
            return _Done(1)  # not on this machine yet
        if args[0] == "pull":
            pulls.append((args[1], timeout))
        return None

    _wrap_run(monkeypatch, react)
    pid = _register(client, PY_APP_REDIS)
    wait_ready(client, pid)
    assert _wait_sandbox(client, pid)["sandbox"]["status"] == "running"
    assert pulls == [("redis:7.4.1-alpine", settings.sandbox_build_timeout_s)]
    client.delete(f"/api/v1/products/{pid}")


def test_failed_download_is_reported(client, fake_docker, monkeypatch):
    _wrap_run(monkeypatch, lambda a, t: _Done(1, "manifest unknown") if a[:2] == ["image", "inspect"] or a[0] == "pull" else None)
    pid = _register(client, PY_APP_REDIS)
    wait_ready(client, pid)
    sb = _wait_sandbox(client, pid)["sandbox"]
    assert (sb["status"], sb["detail"]) == ("failed", "Redis couldn't be downloaded · see logs")
    assert "manifest unknown" in client.get(f"/api/v1/products/{pid}/sandbox/logs").text
    client.delete(f"/api/v1/products/{pid}")


def test_docker_timeout_while_starting_a_database_fails_instead_of_hanging(client, fake_docker, monkeypatch):
    import subprocess

    def react(args, timeout):
        if args[0] == "create":
            raise subprocess.TimeoutExpired(args, timeout)
        return None

    _wrap_run(monkeypatch, react)
    pid = _register(client, PY_APP_REDIS)
    wait_ready(client, pid)
    sb = _wait_sandbox(client, pid)["sandbox"]
    assert (sb["status"], sb["detail"]) == ("failed", "Docker didn't answer in time while starting the database")
    client.delete(f"/api/v1/products/{pid}")


def test_unexpected_error_never_leaves_the_sandbox_starting(client, fake_docker, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(sandbox, "_pull_services", boom)
    pid = _register(client, PY_APP_REDIS)
    wait_ready(client, pid)
    sb = _wait_sandbox(client, pid)["sandbox"]
    assert (sb["status"], sb["detail"]) == ("failed", "Something went wrong while starting · try again")
    client.delete(f"/api/v1/products/{pid}")


def test_a_briefly_locked_secrets_file_is_retried_and_never_fails_the_build(tmp: Path, monkeypatch):
    path = tmp / "app.env"
    path.write_text("TOKEN=s3cret\n", encoding="utf-8")
    real = Path.unlink
    calls = {"n": 0}

    def locked_twice(self, missing_ok=False):
        calls["n"] += 1
        if self == path and calls["n"] <= 2:
            raise PermissionError("[WinError 32] used by another process")
        return real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked_twice)
    assert docker.remove_secret_file(path, wait_s=0) is True and not path.exists() and calls["n"] == 3


def test_a_secrets_file_that_stays_locked_is_blanked_so_nothing_secret_stays_on_disk(tmp: Path, monkeypatch):
    path = tmp / "app.env"
    path.write_text("TOKEN=s3cret\n", encoding="utf-8")
    monkeypatch.setattr(Path, "unlink", lambda self, missing_ok=False: (_ for _ in ()).throw(PermissionError("locked")))
    assert docker.remove_secret_file(path, attempts=3, wait_s=0) is False  # it did not fail the caller ...
    assert path.read_text(encoding="utf-8") == ""  # ... and the secret is gone from it
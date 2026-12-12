from pathlib import Path

from app.products.discovery import analyze


def build(root: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    return root


def test_full_stack_app(tmp: Path):
    root = build(
        tmp,
        {
            "package.json": '{"scripts":{"dev":"vite"},"dependencies":{"react":"18"},"devDependencies":{"vite":"5"}}',
            "src/App.tsx": "x",
            "api/requirements.txt": "fastapi==0.115\n# comment\nuvicorn>=0.3\n",
            "api/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
            "api/openapi.json": '{"openapi":"3.0.0","info":{"title":"Shop"},"paths":{"/a":{"get":{},"post":{}}}}',
            "playwright.config.ts": "",
            "Dockerfile": "FROM python",
            "node_modules/x/index.js": "ignored",
        },
    )
    d = analyze(root)
    assert d["applicationType"] == "full-stack"
    assert {"React", "Vite", "FastAPI"} <= set(d["frameworks"])
    assert {"npm", "pip"} <= set(d["packageManagers"])
    assert {"command": "npm run dev", "source": "package.json"} in d["startCommands"]
    assert any(c["command"] == "uvicorn api.main:app" for c in d["startCommands"])
    assert d["apiSpecs"] == [{"path": "api/openapi.json", "format": "OpenAPI 3.0.0", "title": "Shop", "operations": 2}]
    assert d["runtimeApiSpec"] == "/openapi.json"
    assert {"tool": "Playwright", "path": "playwright.config.ts"} in d["testConfigs"]
    assert "Dockerfile" in d["containerFiles"]
    assert d["runnable"]["status"] == "blocked"
    assert all("node_modules" not in s["source"] for s in d["startCommands"])


def test_backend_only(tmp: Path):
    d = analyze(build(tmp, {"pyproject.toml": '[project]\ndependencies = ["Flask>=3"]\n', "app.py": "x"}))
    assert d["applicationType"] == "backend-api"
    assert "Flask" in d["frameworks"]


def test_frameworks_from_imports_without_requirements(tmp: Path):
    d = analyze(build(tmp, {
        "Stress Management Chatbot/app.py": "import os\nfrom dotenv import load_dotenv\nfrom flask import Flask\nfrom flask_cors import CORS\napp = Flask(__name__)\n",
        "Stress Management Chatbot/templates/index.html": "<html></html>",
    }))  # fmt: skip
    assert "Flask" in d["frameworks"]
    assert d["applicationType"] == "full-stack"  # Flask serving HTML templates
    assert {"command": "flask --app app run", "source": "Stress Management Chatbot/app.py"} in d["startCommands"]
    assert set(d["dependencies"]["python"]) >= {"flask", "flask_cors", "dotenv"}
    assert "os" not in d["dependencies"]["python"]


def test_plain_php_is_a_web_app(tmp: Path):
    d = analyze(build(tmp, {"index.php": "<?php include 'db.php'; ?>", "cart.php": "<?php ?>", "css/style.css": "x"}))
    assert "PHP" in d["frameworks"]
    assert d["applicationType"] == "full-stack"


def test_desktop_app(tmp: Path):
    d = analyze(build(tmp, {"bank/banking_app.py": "import tkinter as tk\nfrom tkinter import messagebox\nimport json\n", "bank/data.json": "{}"}))
    assert d["applicationType"] == "desktop"
    assert "Tkinter" in d["frameworks"]


def test_invalid_spec_and_manifest_are_ignored(tmp: Path):
    d = analyze(build(tmp, {"openapi.yaml": "not: [valid", "package.json": "{broken"}))
    assert d["apiSpecs"] == []
    assert d["applicationType"] == "library"


def test_empty(tmp: Path):
    assert analyze(tmp)["applicationType"] == "unknown"

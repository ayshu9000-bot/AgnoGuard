"""Tests for Application Understanding Engine (Phase 3.2)."""

import pytest
from pathlib import Path
from app.intelligence.app_understanding import ApplicationProfile, analyze_application, discover_static_artifacts


def test_discover_static_artifacts(tmp_path: Path):
    # Setup mock repository structure
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "main.py").write_text("from fastapi import FastAPI\napp = FastAPI()", encoding="utf-8")
    (tmp_path / "requirements.txt").write_text("fastapi==0.115.0\nuvicorn\nsqlalchemy\nsqlite3\npytest\n", encoding="utf-8")
    (tmp_path / "Dockerfile").write_text("FROM python:3.12-slim\nCMD [\"uvicorn\", \"app.main:app\"]", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_api.py").write_text("def test_dummy(): pass", encoding="utf-8")

    evidence = discover_static_artifacts(tmp_path)

    assert "Python" in evidence["languages"]
    assert "FastAPI" in evidence["frameworks"]
    assert "pytest" in evidence["test_frameworks"]
    assert "pytest" in evidence["detected_capabilities"]
    assert "docker" in evidence["detected_capabilities"]
    assert "schemathesis" in evidence["detected_capabilities"]
    assert "Dockerfile" in evidence["dockerfiles"]
    assert "app/main.py" in evidence["entrypoints"]


def test_analyze_application_end_to_end(tmp_path: Path):
    (tmp_path / "main.py").write_text("import fastapi", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text("[project]\nname='sample'\ndependencies=['fastapi', 'pytest']", encoding="utf-8")

    profile = analyze_application(tmp_path, run_id="run_0123456789ab")

    assert isinstance(profile, ApplicationProfile)
    assert profile.primary_language == "Python"
    assert "main.py" in profile.entrypoints or "main.py" in profile.evidence_refs
    assert "pytest" in profile.detected_capabilities
    assert profile.summary != ""

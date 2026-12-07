"""Application Understanding Engine for AgnoGuard.

Inspects target source code repositories to deduce languages, frameworks, architecture,
entry points, APIs, databases, containers, and available test/security tools, generating
an evidence-backed ApplicationProfile.
"""

import json
from pathlib import Path
from typing import Any
from pydantic import BaseModel, Field

from .intelligence_service import intelligence_service
from .model_provider import LLMExecutionMetadata


class ApplicationProfile(BaseModel):
    """Evidence-backed architectural and capability profile of an application under assurance."""

    primary_language: str = "unknown"
    languages: list[str] = Field(default_factory=list)
    frameworks: list[str] = Field(default_factory=list)
    architecture_type: str = "monolith"  # e.g. "fastapi_rest", "react_spa", "microservice", "worker"
    entrypoints: list[str] = Field(default_factory=list)
    api_specs: list[str] = Field(default_factory=list)
    database_technologies: list[str] = Field(default_factory=list)
    dockerfiles: list[str] = Field(default_factory=list)
    test_frameworks: list[str] = Field(default_factory=list)
    detected_capabilities: list[str] = Field(default_factory=list)
    summary: str = ""
    evidence_refs: list[str] = Field(default_factory=list)


def discover_static_artifacts(repo_path: Path) -> dict[str, Any]:
    """Deterministically inspects files on disk to gather grounded evidence."""
    evidence = {
        "files": [],
        "languages": set(),
        "frameworks": set(),
        "entrypoints": [],
        "api_specs": [],
        "database_technologies": set(),
        "dockerfiles": [],
        "test_frameworks": set(),
        "detected_capabilities": set(),
    }

    if not repo_path.exists() or not repo_path.is_dir():
        return evidence

    # Scan top-level and first 3 levels of directory tree
    for p in repo_path.glob("**/*"):
        if not p.is_file():
            continue
        rel = str(p.relative_to(repo_path)).replace("\\", "/")
        # Ignore common non-essential dirs
        if any(ignored in rel for ignored in [".git/", "node_modules/", ".venv/", "__pycache__/", ".pytest_cache/"]):
            continue

        lower_name = p.name.lower()
        evidence["files"].append(rel)

        # Languages & Build Tools
        if lower_name.endswith(".py"):
            evidence["languages"].add("Python")
        elif lower_name.endswith((".ts", ".tsx")):
            evidence["languages"].add("TypeScript")
        elif lower_name.endswith((".js", ".jsx")):
            evidence["languages"].add("JavaScript")
        elif lower_name.endswith(".go"):
            evidence["languages"].add("Go")
        elif lower_name.endswith(".rs"):
            evidence["languages"].add("Rust")
        elif lower_name.endswith((".java", ".kt")):
            evidence["languages"].add("Java/Kotlin")

        # Entry points
        if lower_name in ("main.py", "app.py", "server.py", "index.ts", "index.js", "server.js", "app.ts"):
            evidence["entrypoints"].append(rel)

        # Docker / DevOps
        if "dockerfile" in lower_name:
            evidence["dockerfiles"].append(rel)
            evidence["detected_capabilities"].add("docker")
        if lower_name in ("docker-compose.yml", "docker-compose.yaml", "compose.yaml"):
            evidence["detected_capabilities"].add("docker-compose")

        # API specs
        if lower_name in ("openapi.json", "openapi.yaml", "openapi.yml", "swagger.json", "swagger.yaml"):
            evidence["api_specs"].append(rel)
            evidence["detected_capabilities"].add("schemathesis")

        # Tests
        if "pytest" in lower_name or "test_" in lower_name or "_test." in lower_name:
            evidence["test_frameworks"].add("pytest")
            evidence["detected_capabilities"].add("pytest")
        if "locustfile" in lower_name:
            evidence["test_frameworks"].add("locust")
            evidence["detected_capabilities"].add("locust")
        if "playwright" in lower_name or ".spec." in lower_name:
            evidence["test_frameworks"].add("playwright")
            evidence["detected_capabilities"].add("playwright")

        # Framework heuristics via dependency files
        if lower_name in ("requirements.txt", "pyproject.toml", "pipfile"):
            try:
                content = p.read_text(encoding="utf-8", errors="ignore").lower()
                if "fastapi" in content:
                    evidence["frameworks"].add("FastAPI")
                    evidence["detected_capabilities"].add("schemathesis")
                if "flask" in content:
                    evidence["frameworks"].add("Flask")
                if "django" in content:
                    evidence["frameworks"].add("Django")
                if "sqlalchemy" in content or "psycopg" in content or "sqlite" in content:
                    evidence["database_technologies"].add("SQLAlchemy")
                if "postgres" in content:
                    evidence["database_technologies"].add("PostgreSQL")
                if "sqlite" in content:
                    evidence["database_technologies"].add("SQLite")
                if "redis" in content:
                    evidence["database_technologies"].add("Redis")
                if "pytest" in content:
                    evidence["test_frameworks"].add("pytest")
                    evidence["detected_capabilities"].add("pytest")
            except Exception:
                pass

        if lower_name == "package.json":
            try:
                content = p.read_text(encoding="utf-8", errors="ignore").lower()
                if "react" in content:
                    evidence["frameworks"].add("React")
                if "next" in content:
                    evidence["frameworks"].add("Next.js")
                if "express" in content:
                    evidence["frameworks"].add("Express")
                if "playwright" in content:
                    evidence["test_frameworks"].add("playwright")
                    evidence["detected_capabilities"].add("playwright")
                if "jest" in content:
                    evidence["test_frameworks"].add("jest")
            except Exception:
                pass

    return evidence


def analyze_application(repo_path: Path | str, run_id: str | None = None) -> ApplicationProfile:
    """Produces an evidence-grounded ApplicationProfile for a repository.

    Uses deterministic static scanning first, then refines summary and architecture classification
    with the intelligence layer.
    """
    path_obj = Path(repo_path)
    static_data = discover_static_artifacts(path_obj)

    langs = sorted(list(static_data["languages"]))
    primary_lang = langs[0] if langs else "Python"
    frameworks = sorted(list(static_data["frameworks"]))
    test_frameworks = sorted(list(static_data["test_frameworks"]))
    capabilities = sorted(list(static_data["detected_capabilities"]))
    databases = sorted(list(static_data["database_technologies"]))
    entrypoints = static_data["entrypoints"][:5]
    dockerfiles = static_data["dockerfiles"][:5]
    api_specs = static_data["api_specs"][:5]

    # Deterministic base profile
    arch_type = "fastapi_rest" if "FastAPI" in frameworks else ("microservice" if dockerfiles else "monolith")
    base_summary = f"{primary_lang} application using {', '.join(frameworks) if frameworks else 'standard libraries'}."

    profile = ApplicationProfile(
        primary_language=primary_lang,
        languages=langs,
        frameworks=frameworks,
        architecture_type=arch_type,
        entrypoints=entrypoints,
        api_specs=api_specs,
        database_technologies=databases,
        dockerfiles=dockerfiles,
        test_frameworks=test_frameworks,
        detected_capabilities=capabilities,
        summary=base_summary,
        evidence_refs=entrypoints + dockerfiles + api_specs,
    )

    # Enhance with intelligence reasoning if available
    try:
        task_prompt = (
            "Analyze this application structure and synthesize the architecture type and executive summary. "
            "Explicitly classify whether it is full-stack (frontend + backend), frontend-only, backend-only, or mobile "
            "(.apk/.aab/.ipa/Flutter/React Native). Note: HTML/CSS templates with Python/Node backends are web full-stack, "
            "not mobile. Return valid JSON matching the ApplicationProfile schema."
        )
        context = {
            "languages": langs,
            "frameworks": frameworks,
            "entrypoints": entrypoints,
            "api_specs": api_specs,
            "dockerfiles": dockerfiles,
            "test_frameworks": test_frameworks,
            "databases": databases,
        }
        enhanced, _ = intelligence_service.ask_structured(
            task_prompt=task_prompt,
            schema=ApplicationProfile,
            untrusted_context=context,
            run_id=run_id,
        )
        # Preserve grounded attributes discovered from disk if model left them blank/unknown
        if enhanced.primary_language in ("unknown", "") and profile.primary_language != "unknown":
            enhanced.primary_language = profile.primary_language
        if not enhanced.languages and profile.languages:
            enhanced.languages = profile.languages
        if not enhanced.frameworks and profile.frameworks:
            enhanced.frameworks = profile.frameworks
        if not enhanced.entrypoints and profile.entrypoints:
            enhanced.entrypoints = profile.entrypoints
        if not enhanced.api_specs and profile.api_specs:
            enhanced.api_specs = profile.api_specs
        if not enhanced.dockerfiles and profile.dockerfiles:
            enhanced.dockerfiles = profile.dockerfiles
        if not enhanced.database_technologies and profile.database_technologies:
            enhanced.database_technologies = profile.database_technologies
        if not enhanced.summary and profile.summary:
            enhanced.summary = profile.summary
        if enhanced.architecture_type in ("unknown", "monolith") and profile.architecture_type != "monolith":
            enhanced.architecture_type = profile.architecture_type

        # Preserve grounded evidence refs from static scan
        enhanced.evidence_refs = list(set(profile.evidence_refs + enhanced.evidence_refs))
        # Ensure detected capabilities from filesystem are not lost
        enhanced.detected_capabilities = list(set(capabilities + enhanced.detected_capabilities))
        return enhanced
    except Exception:
        # Fall back gracefully to deterministic profile
        return profile

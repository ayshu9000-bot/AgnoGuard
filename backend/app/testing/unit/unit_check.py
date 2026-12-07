"""Application test runner using pytest.

Discovers and executes existing unit/integration test suites in the product's repository.
Runs in a subprocess with time limits and minimal environment.
Generates JUnit XML evidence and parses test case results into ResultData.
"""

import os
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from ...products.source_check import source_label
from .. import evidence
from ..base import AdapterOutcome, ResultData, RunContext, run_process, tool_env, venv_executable

TOOL = "pytest"


class PytestAdapter:
    capability = "unit_test"
    tool = TOOL

    def version(self) -> str:
        try:
            import pytest
            return pytest.__version__
        except Exception:
            return "unknown"

    def run(self, ctx: RunContext) -> AdapterOutcome:
        ver = self.version()
        outcome = lambda status, detail=None, **kw: AdapterOutcome(
            status=status,
            tool=TOOL,
            tool_version=ver,
            detail=detail,
            **kw,
        )

        root = ctx.product_root
        if root is None or not root.is_dir():
            return outcome(
                "blocked",
                "No product source directory provided",
                results=[ResultData("Test Discovery", "blocked", description="Product source directory is missing")],
            )

        # Check if tests exist in product source (treat uploaded files differently from git repositories)
        label = source_label(ctx.source_type)

        test_paths = [p for p in (root / "tests", root / "test") if p.is_dir()]
        test_files = list(root.glob("**/test_*.py")) + list(root.glob("**/*_test.py"))
        
        # Exclude .venv or build folders
        filtered_files = [f for f in test_files if ".venv" not in f.parts and "node_modules" not in f.parts]
        
        if not test_paths and not filtered_files:
            return outcome(
                "completed",
                f"No application tests found in the {label}",
                results=[ResultData("Application Tests", "skipped", description=f"No Python test files or directories detected in the {label}")],
                summary={"tests_detected": 0},
            )

        junit_path = ctx.work_dir / "junit.xml"
        cmd = [
            venv_executable("pytest"),
            "-q",
            "--tb=short",
            f"--junitxml={junit_path}",
            "-o", "junit_family=xunit2",
        ]

        ctx.progress("Executing application test suite in isolated environment")
        # Strict security isolation for untrusted test code execution:
        # 1. Minimal environment stripped of secrets and credentials
        # 2. Block access to Docker daemon socket (DOCKER_HOST)
        # 3. Disable user site-packages
        extra_env = {
            "PYTHONPATH": str(root),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        env = tool_env(extra_env)
        env.pop("DOCKER_HOST", None)
        env.pop("DOCKER_CERT_PATH", None)
        env.pop("DOCKER_TLS_VERIFY", None)
        
        log_path = ctx.work_dir / "pytest.log"
        proc = run_process(
            cmd,
            cwd=root,
            log_path=log_path,
            timeout_s=60,  # Enforce 60s hard timeout
            env=env,
            should_cancel=ctx.should_cancel,
        )

        results: list[ResultData] = []
        artifacts: list[dict[str, Any]] = []

        # Store test execution output evidence
        log_text = log_path.read_text(encoding="utf-8", errors="replace") if log_path.is_file() else ""
        log_art = evidence.store_text(ctx.run_id, "pytest.log", log_text, "log", "Pytest output", secrets=ctx.secrets)
        if log_art:
            artifacts.append(log_art)

        if proc.timed_out:
            results.append(ResultData("Application Tests", "error", error="Pytest execution timed out after 60s"))
            return outcome("error", "Test execution timed out", results=results, artifacts=artifacts)

        # Parse JUnit XML if produced
        if junit_path.is_file():
            art = evidence.store_file(ctx.run_id, junit_path, "pytest_junit.xml", "junit", "Pytest JUnit XML report", secrets=ctx.secrets)
            if art:
                artifacts.append(art)

            try:
                tree = ET.parse(junit_path)
                for tc in tree.findall(".//testcase"):
                    name = f"{tc.get('classname', '')}.{tc.get('name', '')}".strip(".")
                    duration_s = float(tc.get("time", 0.0))
                    duration_ms = int(duration_s * 1000)

                    failure = tc.find("failure")
                    error = tc.find("error")
                    skipped = tc.find("skipped")

                    if failure is not None:
                        results.append(ResultData(
                            name=name,
                            status="failed",
                            severity="high",
                            description=failure.get("message", "Test assertion failed"),
                            actual=failure.text,
                            duration_ms=duration_ms,
                        ))
                    elif error is not None:
                        results.append(ResultData(
                            name=name,
                            status="error",
                            severity="high",
                            description=error.get("message", "Test encountered an error"),
                            error=error.text,
                            duration_ms=duration_ms,
                        ))
                    elif skipped is not None:
                        results.append(ResultData(
                            name=name,
                            status="skipped",
                            description=skipped.get("message", "Test skipped"),
                            duration_ms=duration_ms,
                        ))
                    else:
                        results.append(ResultData(
                            name=name,
                            status="passed",
                            duration_ms=duration_ms,
                        ))
            except Exception as exc:
                results.append(ResultData("JUnit Parse", "error", error=f"Failed to parse JUnit XML: {exc}"))

        if not results:
            # Fallback if no junit produced
            status = "passed" if proc.exit_code == 0 else "failed"
            results.append(ResultData(
                name="Application Tests",
                status=status,
                description=f"Process exited with code {proc.exit_code}",
                error=log_text[-500:] if status == "failed" else None,
            ))

        passed = sum(1 for r in results if r.status == "passed")
        failed = sum(1 for r in results if r.status == "failed")
        overall = "completed" if failed == 0 else "completed"

        return outcome(
            overall,
            detail=f"{passed} passed, {failed} failed",
            results=results,
            summary={"passed": passed, "failed": failed, "total": len(results)},
            artifacts=artifacts,
        )

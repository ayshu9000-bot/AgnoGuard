"""Application tests found in the product's repository.

Running them means running the uploader's code, which is only safe inside an isolated
container. That runner does not exist yet, so the tests are reported as not run. They are
never executed on the AgnoGuard server.
"""

from ...products.source_check import source_label
from .base import AdapterOutcome, ResultData, RunContext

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

        why = "Repository tests are not run: AgnoGuard has no isolated test runner yet, and they are never run on the server."
        return outcome(
            "blocked",
            why,
            results=[ResultData("Application Tests", "blocked", description=why)],
            summary={"tests_detected": len(filtered_files)},
        )

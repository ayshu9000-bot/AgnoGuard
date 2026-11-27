"""Built-in Filesystem Tool with strict directory traversal jail."""

from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from app.agent_platform.context import ExecutionContext, SecurityViolationError
from ..base import ToolDefinition, ToolProtocol, ToolResult


class FilesystemParams(BaseModel):
    action: str = Field(..., description="Action: read_file | list_dir")
    path: str = Field(..., description="Relative path within the product repository")


class FilesystemTool(ToolProtocol):
    definition = ToolDefinition(
        name="filesystem_tool",
        description="Inspect files and directory trees within the product source tree.",
        parameters_schema=FilesystemParams,
        destructive=False,
        needs_approval=False,
    )

    def execute(self, ctx: ExecutionContext, arguments: dict[str, Any]) -> ToolResult:
        if not ctx.product_root:
            return ToolResult(status="error", error="Product root directory is not configured for this context.")

        root = Path(ctx.product_root).resolve()
        req_path = arguments.get("path", "").strip()

        # Resolve path safely within product root boundary
        target_path = (root / req_path).resolve()
        try:
            target_path.relative_to(root)
        except ValueError:
            raise SecurityViolationError(f"Directory traversal denied: path '{req_path}' escapes product root.")

        action = arguments.get("action", "read_file")

        if action == "list_dir":
            if not target_path.exists() or not target_path.is_dir():
                return ToolResult(status="error", error=f"Directory does not exist: {req_path}")
            items = [p.name for p in target_path.iterdir()][:100]
            return ToolResult(status="success", data={"items": items, "path": req_path})

        if action == "read_file":
            if not target_path.exists() or not target_path.is_file():
                return ToolResult(status="error", error=f"File not found: {req_path}")
            if target_path.stat().st_size > 2 * 1024 * 1024:
                return ToolResult(status="error", error="File exceeds 2MB read limit.")

            try:
                content = target_path.read_text(encoding="utf-8", errors="replace")
                # Redact any secrets found in file content
                scrubbed = ctx.redactor.scrub(content)
                return ToolResult(status="success", data={"content": scrubbed, "path": req_path})
            except Exception as e:
                return ToolResult(status="error", error=f"Could not read file: {e}")

        return ToolResult(status="error", error=f"Unsupported action '{action}'")

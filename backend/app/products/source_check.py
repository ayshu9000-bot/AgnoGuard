"""What is wrong with an upload, found before any build is tried.

Two jobs:
1. `unwrap_nested_package`: a .zip that only holds one .apk / .aab / .ipa is that package. It is
   validated and unpacked like a direct upload, instead of being analysed as "one unknown file".
2. `find_issues`: plain, factual problems with the uploaded source (empty, no code AgnoGuard
   recognises, nothing that can run, an archive inside the archive, a damaged package). They are
   shown on the product page and handed to the AI model, which explains them and how to fix them
   (`explain.request_intake`).

Facts only: every issue names the files that show it. Nothing here changes a test result.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .intake import IntakeError, safe_extract_zip, validate_mobile_artifact

MOBILE_EXTS = {".apk": "apk", ".aab": "aab", ".ipa": "ipa"}
ARCHIVE_EXTS = (".zip", ".tar", ".tar.gz", ".tgz", ".rar", ".7z", ".gz", ".bz2", ".xz")
_JUNK = {"__MACOSX", ".DS_Store", "Thumbs.db", "desktop.ini"}


# Issues that mean there is nothing to test: nothing may be built, run or sent to an agent.
BLOCKING_CODES = ("empty", "no-source")


def source_label(source_type: str | None) -> str:
    """What the user gave us, in their words. Only a GitHub link is ever called a repository."""
    return "repository" if (source_type or "").lower() == "github" else "uploaded file"


def blocking_reason(source_type: str | None, discovery: dict[str, Any] | None) -> str | None:
    """Why this source can't be tested at all (said to the user), or None."""
    issues = (discovery or {}).get("sourceIssues") or []
    found = {i.get("code"): i for i in issues}
    code = next((c for c in BLOCKING_CODES if c in found), None)
    if code is None:
        return None
    is_repo = source_label(source_type) == "repository"
    advice = (
        "Check that the link and branch point to the project's code."
        if is_repo
        else "Upload a ZIP of the project folder with its source code, or a .apk, .aab or .ipa file."
    )
    what = "No files were found" if code == "empty" else "No code files were found"
    extra = "".join(f" {i['detail']}" for i in issues if i.get("code") == "nested-archive")
    return f"{what} in the {source_label(source_type)}, so nothing was tested.{extra} {advice}"


def _meaningful(root: Path) -> list[Path]:
    """Top-level files and folders, without OS junk."""
    return [p for p in root.iterdir() if p.name not in _JUNK and not p.name.startswith("._")]


def unwrap_nested_package(ws: Path, root: Path) -> tuple[Path, str | None]:
    """If `root` is just one mobile package, unpack that package as the source.

    Returns (new root, package kind) or (root, None) when there is nothing to unwrap.
    Raises IntakeError when the package inside is damaged.
    """
    entries = _meaningful(root)
    if len(entries) != 1 or not entries[0].is_file():
        return root, None
    inner = entries[0]
    kind = MOBILE_EXTS.get(inner.suffix.lower())
    if kind is None:
        return root, None
    try:
        validate_mobile_artifact(inner, kind)
    except IntakeError as exc:
        raise IntakeError(f"The .zip holds {inner.name}, which is damaged: {exc}") from exc
    artifact = ws / f"artifact.{kind}"
    shutil.copy2(inner, artifact)
    unpacked = ws / "source_package"
    shutil.rmtree(unpacked, ignore_errors=True)
    safe_extract_zip(artifact, unpacked, unwrap=False)
    source = ws / "source"
    shutil.rmtree(source, ignore_errors=True)
    unpacked.rename(source)
    return source, kind


def _issue(code: str, title: str, detail: str, severity: str = "warning") -> dict[str, str]:
    return {"code": code, "title": title, "detail": detail, "severity": severity}


def find_issues(discovery: dict[str, Any] | None, root: Path | None) -> list[dict[str, str]]:
    """Problems with the uploaded source that stop AgnoGuard from building or testing it."""
    d = discovery or {}
    issues: list[dict[str, str]] = []
    files = d.get("fileCount") or 0
    app_type = d.get("applicationType")
    top = sorted(p.name for p in _meaningful(root))[:10] if root and root.is_dir() else []
    shown = ", ".join(top) or "nothing"

    if files == 0:
        return [_issue("empty", "The upload is empty", "The archive has no files in it.", "error")]

    archives = [n for n in top if n.lower().endswith(ARCHIVE_EXTS)]
    if archives:
        issues.append(_issue("nested-archive", "An archive inside the archive",
                             f"The upload contains {', '.join(archives)}. AgnoGuard doesn't open archives inside archives: upload the inner one directly, or zip the project folder itself.", "error"))  # fmt: skip

    # A Dockerfile alone is still something to build and test.
    no_code = not d.get("languages") and not d.get("frameworks") and not d.get("containerFiles")
    if no_code and app_type not in ("mobile-artifact",):
        issues.append(_issue("no-source", "No source code AgnoGuard recognises",
                             f"{files} file(s) found ({shown}), but no programming language, framework or build file AgnoGuard knows.", "error"))  # fmt: skip

    runnable = d.get("startCommands") or d.get("containerFiles")
    if app_type in ("library", "unknown") and not no_code and not runnable:
        issues.append(_issue("nothing-to-run", "Nothing that runs as an app",
                             "No web framework, start command or Dockerfile was found, so there is no app to start in the sandbox. Only the security scan can run.", "info"))  # fmt: skip

    if d.get("truncated"):
        issues.append(_issue("too-many-files", "Only part of the upload was analysed",
                             f"The upload has more files than AgnoGuard analyses ({files}). Remove build output and dependencies (node_modules, build/, dist/) from the archive.", "warning"))  # fmt: skip
    return issues


def failure_issue(message: str) -> dict[str, str]:
    """The intake itself failed (bad archive, download error, limits)."""
    return _issue("intake-failed", "The upload couldn't be prepared", message, "error")


def validate_source_for_run(
    source_type: str | None,
    discovery: dict[str, Any] | None,
    root: Path | None,
) -> str | None:
    """Pre-flight check before launching any assessment/agent workflow.

    Treats uploaded files/archives (`zip`, `apk`, `aab`, `ipa`) separately from
    Git repositories (`github`), and rejects empty or non-code folders immediately
    instead of passing them into downstream test/agent pipelines.
    """
    kind = (source_type or "").strip().lower()
    is_repo = kind == "github"
    label = "repository" if is_repo else "uploaded file/folder"

    if root is None or not root.is_dir():
        return f"The {label} directory could not be found on disk. Please re-upload or re-sync the source before running tests."

    has_files = any(
        p.is_file() and p.name not in _JUNK and not p.name.startswith("._")
        for p in root.rglob("*")
    )
    if not has_files:
        if is_repo:
            return "The repository is empty (no files found). Check the repository URL/branch and try again."
        return "The uploaded folder is empty (no code or package files found). Upload a project folder with source code or a valid .apk/.aab/.ipa."

    issues = (discovery or {}).get("sourceIssues") or find_issues(discovery, root)
    for issue in issues:
        if issue.get("severity") != "error":
            continue
        code = issue.get("code")
        if code == "no-source":
            if is_repo:
                return "No recognizable source code or build files were found in the repository. Verify the repository URL and branch point to a valid project."
            return "No recognizable source code, framework, or mobile package was found in the uploaded file. Upload a zipped project folder or a valid .apk/.aab/.ipa (uploaded files are not treated as repositories)."
        return issue.get("detail") or issue.get("title") or f"The {label} has blocking source issues."
    return None


def discovery_of(product_id: str) -> dict[str, Any]:
    """The product's stored analysis (frameworks, hybrid parts, ...), for code that only has its id."""
    from ..db import SessionLocal  # late import: this module is otherwise free of the database
    from ..models import Product

    with SessionLocal() as db:
        product = db.get(Product, product_id) if product_id else None
        return dict((product.discovery or {}) if product else {})


def source_type_of(product_id: str) -> str:
    """The product's stored source type ("github", "zip", "apk", …), for code that only has its id."""
    from ..db import SessionLocal  # late import: this module is otherwise free of the database
    from ..models import Product

    with SessionLocal() as db:
        product = db.get(Product, product_id) if product_id else None
        return (product.source_type or "") if product else ""

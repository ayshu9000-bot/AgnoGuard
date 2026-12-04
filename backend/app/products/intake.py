"""Safe intake of product source: ZIP extraction and GitHub archive download.

Nothing here executes product code. Archives are validated entry by entry:
path traversal, absolute paths, symlinks, device names, file-count and size
limits, and compression-ratio (zip bomb) checks.
"""

import re
import shutil
import stat
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

import httpx

from ..config import settings


class IntakeError(Exception):
    """A problem with the user's input, shown to the user as-is."""


@dataclass(frozen=True)
class Limits:
    max_files: int
    max_total_bytes: int
    max_ratio: int

    @classmethod
    def from_settings(cls) -> "Limits":
        return cls(
            max_files=settings.max_files,
            max_total_bytes=settings.max_extracted_mb * 1024 * 1024,
            max_ratio=settings.max_compression_ratio,
        )


_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
_CHUNK = 1024 * 1024


def _safe_member_path(name: str) -> PurePosixPath | None:
    """Validate an archive member name. Returns None for entries to skip; raises on attacks."""
    name = name.replace("\\", "/")
    if not name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        raise IntakeError("Archive contains absolute paths.")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise IntakeError("Archive contains unsafe paths (..).")
    if not parts:
        return None
    for p in parts:
        if ":" in p or p.split(".")[0].lower() in _WINDOWS_RESERVED or p.endswith((" ", ".")):
            return None  # not representable safely on Windows; skip
    return PurePosixPath(*parts)


def safe_extract_zip(zip_path: Path, dest: Path, limits: Limits | None = None, unwrap: bool = True) -> Path:
    """Extract into `dest` and return the source root (single top-level folder is unwrapped).

    unwrap=False keeps the archive's own layout: an .ipa holds only `Payload/`, and that folder
    is what marks it as an iOS app."""
    limits = limits or Limits.from_settings()
    dest.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest.resolve()

    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise IntakeError("Not a valid ZIP file.") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > limits.max_files:
            raise IntakeError(f"Too many files (limit {limits.max_files:,}).")
        declared = sum(i.file_size for i in infos)
        if declared > limits.max_total_bytes:
            raise IntakeError(f"Archive too large when extracted (limit {limits.max_total_bytes // (1024 * 1024)} MB).")

        written = 0
        for info in infos:
            rel = _safe_member_path(info.filename)
            if rel is None:
                continue
            mode = (info.external_attr >> 16) & 0o170000
            if mode == stat.S_IFLNK:
                continue  # never follow or create symlinks
            target = (dest / rel).resolve()
            if target != dest_resolved and dest_resolved not in target.parents:
                raise IntakeError("Archive contains unsafe paths.")
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if info.compress_size and info.file_size > 1024 * 1024 and info.file_size / info.compress_size > limits.max_ratio:
                raise IntakeError("Archive looks like a zip bomb.")
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with zf.open(info) as src, open(target, "wb") as out:
                    # Count real bytes: declared sizes can lie.
                    while chunk := src.read(_CHUNK):
                        written += len(chunk)
                        if written > limits.max_total_bytes:
                            raise IntakeError("Archive too large when extracted.")
                        out.write(chunk)
            except OSError:
                continue  # e.g. path too long on Windows; skip that file

    entries = [p for p in dest.iterdir()]
    if unwrap and len(entries) == 1 and entries[0].is_dir():
        return entries[0]
    return dest


# ── GitHub ───────────────────────────────────────────────────────────────────
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_REF_PART = re.compile(r"^[A-Za-z0-9._@+-]{1,100}$")
_GITHUB_HOSTS = {"github.com", "api.github.com", "codeload.github.com"}
_URL_HINT = "Use a GitHub link like https://github.com/owner/repo"


@dataclass(frozen=True)
class GitHubRepo:
    owner: str
    repo: str
    # What followed /tree/ or /blob/: a branch, tag or commit, possibly followed by a folder path.
    ref: str | None

    @property
    def url(self) -> str:
        return f"https://github.com/{self.owner}/{self.repo}"


@dataclass(frozen=True)
class ResolvedSource:
    ref: str
    subdir: str | None  # folder inside the repo the link pointed at


def parse_github_url(url: str) -> GitHubRepo:
    """Accept the links people actually paste: with or without https://, www., .git, a trailing
    slash, ?query/#fragment, git@github.com:owner/repo, and links to a branch, folder or file."""
    s = url.strip()
    ssh = re.match(r"^git@github\.com:(?P<path>.+)$", s)
    if ssh:
        s = "https://github.com/" + ssh["path"]
    if not re.match(r"^[a-z][a-z0-9+.-]*://", s, re.I):
        s = "https://" + s
    parsed = urlparse(s)
    if parsed.scheme not in ("http", "https") or (parsed.hostname or "").lower() not in ("github.com", "www.github.com"):
        raise IntakeError(_URL_HINT)
    if parsed.username or parsed.password or parsed.port:
        raise IntakeError(_URL_HINT)
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        raise IntakeError(_URL_HINT)
    owner, repo = parts[0], parts[1].removesuffix(".git")
    if not _OWNER.match(owner) or not _REPO.match(repo) or repo in (".", ".."):
        raise IntakeError(_URL_HINT)

    ref = None
    if len(parts) >= 4 and parts[2] in ("tree", "blob", "commit"):
        rest = parts[3:]
        if parts[2] == "blob":
            rest = rest[:-1]  # drop the file name; keep its folder
        if any(not _REF_PART.match(p) or p in (".", "..") for p in rest):
            raise IntakeError("That branch or folder name isn't supported.")
        ref = "/".join(rest) or None
    return GitHubRepo(owner=owner, repo=repo, ref=ref)


def _check_host(response: httpx.Response) -> None:
    host = urlparse(str(response.url)).hostname
    if host not in _GITHUB_HOSTS:
        raise IntakeError("GitHub redirected to an unexpected host.")


def _raise_for_github(r: httpx.Response) -> None:
    if r.status_code in (403, 429) and (r.headers.get("x-ratelimit-remaining") == "0" or r.status_code == 429):
        reset = r.headers.get("x-ratelimit-reset", "")
        when = ""
        if reset.isdigit():
            from datetime import datetime

            when = f" after {datetime.fromtimestamp(int(reset)).strftime('%H:%M')}"
        raise IntakeError(f"GitHub's hourly download limit was reached. Try again{when}.")
    if r.status_code == 404:
        if settings.github_token:
            raise IntakeError("Repository not found. Check the link, and that the GitHub token can read it.")
        raise IntakeError("Repository not found. Check the link. For a private repo, set AGNOGUARD_GITHUB_TOKEN in backend/.env.")
    if r.status_code == 401:
        raise IntakeError("The GitHub token in backend/.env is invalid or expired.")
    if r.status_code >= 400:
        raise IntakeError(f"GitHub returned an error ({r.status_code}). Try again.")


def _branches(client: httpx.Client, base: str) -> list[str]:
    r = client.get(f"{base}/branches", params={"per_page": 10})
    return [b["name"] for b in r.json()] if r.status_code == 200 else []


def _is_empty(client: httpx.Client, base: str) -> bool:
    # GitHub answers 409 "Git Repository is empty" for repos with no commits.
    return client.get(f"{base}/commits", params={"per_page": 1}).status_code == 409


def _resolve(client: httpx.Client, base: str, repo: GitHubRepo) -> ResolvedSource:
    info = client.get(base)
    _raise_for_github(info)
    default = str(info.json().get("default_branch") or "main")
    if _is_empty(client, base):
        raise IntakeError("This repository is empty. Push some code to it first.")
    if not repo.ref:
        return ResolvedSource(default, None)

    # "/tree/main/src/app" may mean branch "main" + folder "src/app", or branch "main/src" + folder "app".
    # Try the longest name that exists as a branch, tag or commit.
    parts = repo.ref.split("/")
    for i in range(len(parts), 0, -1):
        candidate = "/".join(parts[:i])
        r = client.get(f"{base}/commits/{candidate}", headers={"Accept": "application/vnd.github.sha"})
        if r.status_code == 200:
            return ResolvedSource(candidate, "/".join(parts[i:]) or None)
        if r.status_code in (403, 429):
            _raise_for_github(r)
    names = _branches(client, base)
    hint = f" Branches: {', '.join(names)}." if names else ""
    raise IntakeError(f"Branch '{parts[0]}' not found.{hint}")


def download_github_archive(repo: GitHubRepo, dest_zip: Path, max_bytes: int | None = None) -> ResolvedSource:
    """Download the repository as a ZIP (no git, no hooks)."""
    max_bytes = max_bytes or settings.max_upload_mb * 1024 * 1024
    headers = {"User-Agent": "AgnoGuard", "Accept": "application/vnd.github+json"}
    token = settings.github_token.get_secret_value().strip() if settings.github_token else ""
    if token:  # private repos + 5000 requests/hour; sent only to GitHub hosts (see _check_host)
        headers["Authorization"] = f"Bearer {token}"
    base = f"https://api.github.com/repos/{repo.owner}/{repo.repo}"
    with httpx.Client(
        timeout=settings.github_timeout_s,
        follow_redirects=True,
        headers=headers,
        event_hooks={"response": [_check_host]},
    ) as client:
        source = _resolve(client, base, repo)
        with client.stream("GET", f"{base}/zipball/{source.ref}") as r:
            if r.status_code != 200:
                r.read()
                _raise_for_github(r)
            size = 0
            with open(dest_zip, "wb") as out:
                for chunk in r.iter_bytes(_CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise IntakeError(f"Repository is larger than {max_bytes // (1024 * 1024)} MB.")
                    out.write(chunk)
    return source


def validate_mobile_artifact(archive_path: Path, ext: str) -> dict[str, Any]:
    """Validate an Android (.apk/.aab) or iOS (.ipa) archive without executing it."""
    kind = ext.lower().lstrip(".")
    try:
        with zipfile.ZipFile(archive_path) as zf:
            names = [n.replace("\\", "/") for n in zf.namelist()]
    except zipfile.BadZipFile as exc:
        raise IntakeError(_damaged_reason(archive_path, kind)) from exc

    if kind == "apk":
        if "AndroidManifest.xml" not in names:
            raise IntakeError("Invalid APK: missing AndroidManifest.xml.")
        dex_count = sum(1 for n in names if n.startswith("classes") and n.endswith(".dex"))
        return {"platform": "android", "artifactType": "apk", "dexCount": dex_count, "entries": len(names)}
    if kind == "aab":
        if "BundleConfig.pb" not in names and "base/manifest/AndroidManifest.xml" not in names:
            raise IntakeError("Invalid AAB: missing BundleConfig.pb / AndroidManifest.xml.")
        return {"platform": "android", "artifactType": "aab", "entries": len(names)}
    if kind == "ipa":
        has_plist = any(n.startswith("Payload/") and n.endswith(".app/Info.plist") for n in names)
        if not has_plist:
            raise IntakeError("Invalid IPA: missing Payload/*.app/Info.plist.")
        return {"platform": "ios", "artifactType": "ipa", "entries": len(names)}
    raise IntakeError(f"Unsupported mobile artifact type: .{kind}")


def _damaged_reason(path: Path, kind: str) -> str:
    """Why a package isn't a readable ZIP, in words the owner can act on."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4)
            sample = fh.read(4 * 1024 * 1024)
    except OSError:
        return f"Not a valid .{kind} package."
    # Binary bytes replaced by U+FFFD ("EF BF BD"): the file went through a text conversion.
    if sample.count(b"\xef\xbf\xbd") > 100:
        return (f"The .{kind} file is damaged: it was saved or copied as text, which replaced its binary bytes. "
                "Build it again or copy the original file (not via a text editor, chat or text download).")  # fmt: skip
    if head != b"PK\x03\x04":
        return f"This is not a .{kind} package: the file doesn't start like one (it may be renamed or incomplete)."
    return f"The .{kind} file is incomplete or damaged (its file index can't be read). Upload the original file again."

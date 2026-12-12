import stat
import zipfile
from pathlib import Path

import pytest

from app.products.intake import IntakeError, Limits, parse_github_url, safe_extract_zip

from .conftest import make_zip

LIMITS = Limits(max_files=100, max_total_bytes=5 * 1024 * 1024, max_ratio=50)


def write(tmp: Path, data: bytes) -> Path:
    p = tmp / "in.zip"
    p.write_bytes(data)
    return p


def test_extracts_and_unwraps_single_root(tmp: Path):
    root = safe_extract_zip(write(tmp, make_zip({"repo/a.txt": "a", "repo/sub/b.txt": "b"})), tmp / "out", LIMITS)
    assert root.name == "repo"
    assert (root / "sub" / "b.txt").read_text() == "b"


@pytest.mark.parametrize("name", ["../evil.txt", "a/../../evil.txt", "/etc/passwd", "C:/Windows/evil.txt", "..\\evil.txt"])
def test_rejects_path_traversal(tmp: Path, name: str):
    with pytest.raises(IntakeError):
        safe_extract_zip(write(tmp, make_zip({name: "x"})), tmp / "out", LIMITS)
    assert not (tmp / "evil.txt").exists()


def test_skips_symlinks(tmp: Path):
    p = tmp / "in.zip"
    with zipfile.ZipFile(p, "w") as zf:
        info = zipfile.ZipInfo("repo/link")
        info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(info, "/etc/passwd")
        zf.writestr("repo/ok.txt", "ok")
    root = safe_extract_zip(p, tmp / "out", LIMITS)
    assert not (root / "link").exists()
    assert (root / "ok.txt").exists()


def test_skips_windows_reserved_names(tmp: Path):
    root = safe_extract_zip(write(tmp, make_zip({"repo/CON.txt": "x", "repo/a:b": "x", "repo/fine.txt": "y"})), tmp / "out", LIMITS)
    assert sorted(p.name for p in root.iterdir()) == ["fine.txt"]


def test_rejects_too_many_files(tmp: Path):
    with pytest.raises(IntakeError, match="Too many files"):
        safe_extract_zip(write(tmp, make_zip({f"r/{i}.txt": "x" for i in range(101)})), tmp / "out", LIMITS)


def test_rejects_zip_bomb(tmp: Path):
    with pytest.raises(IntakeError, match="zip bomb"):
        safe_extract_zip(write(tmp, make_zip({"r/zeros.bin": b"\0" * (4 * 1024 * 1024)})), tmp / "out", LIMITS)


def test_rejects_oversized(tmp: Path):
    big = Limits(max_files=100, max_total_bytes=1024, max_ratio=10_000)
    with pytest.raises(IntakeError, match="too large"):
        safe_extract_zip(write(tmp, make_zip({"r/a.txt": "x" * 2048})), tmp / "out", big)


def test_rejects_non_zip(tmp: Path):
    with pytest.raises(IntakeError, match="valid ZIP"):
        safe_extract_zip(write(tmp, b"not a zip"), tmp / "out", LIMITS)


@pytest.mark.parametrize(
    "url,expected",
    [
        ("https://github.com/octocat/Hello-World", ("octocat", "Hello-World", None)),
        ("https://github.com/octocat/Hello-World.git", ("octocat", "Hello-World", None)),
        ("https://github.com/a/b/tree/release/1.0", ("a", "b", "release/1.0")),
        # What people paste
        ("github.com/octocat/Hello-World", ("octocat", "Hello-World", None)),
        ("  https://www.github.com/octocat/Hello-World/  ", ("octocat", "Hello-World", None)),
        ("http://github.com/a/b", ("a", "b", None)),
        ("https://github.com/a/b?tab=readme-ov-file#setup", ("a", "b", None)),
        ("git@github.com:a/b.git", ("a", "b", None)),
        ("https://github.com/a/b/issues/3", ("a", "b", None)),
        ("https://github.com/a/b/tree/main/src/api", ("a", "b", "main/src/api")),
        ("https://github.com/a/b/blob/dev/server/app.py", ("a", "b", "dev/server")),
    ],
)
def test_parse_github_url(url, expected):
    r = parse_github_url(url)
    assert (r.owner, r.repo, r.ref) == expected


REJECTED_URLS = [
    "https://gitlab.com/a/b", "https://github.com/a", "https://github.com.evil.com/a/b", "file:///etc",
    "https://user:pw@github.com/a/b", "https://github.com:8443/a/b", "https://github.com/a/b/tree/main/..%2F..",
    "ftp://github.com/a/b",
]  # fmt: skip


def _fake_github(branches: set[str], empty: bool = False, rate_limited: bool = False):
    import httpx

    def handle(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/repos/o/r")
        if rate_limited:
            return httpx.Response(403, headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1893456000"})
        if path == "":
            return httpx.Response(200, json={"default_branch": "main"})
        if path == "/commits":
            return httpx.Response(409 if empty else 200, json=[])
        if path.startswith("/commits/"):
            return httpx.Response(200 if path.removeprefix("/commits/") in branches else 422, text="sha")
        if path == "/branches":
            return httpx.Response(200, json=[{"name": b} for b in sorted(branches)])
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handle), base_url="https://api.github.com")


@pytest.mark.parametrize(
    ("ref", "expected"),
    [
        (None, ("main", None)),
        ("main", ("main", None)),
        ("main/src/api", ("main", "src/api")),
        ("release/1.0", ("release/1.0", None)),  # a branch name with a slash wins over a folder
        ("release/1.0/web", ("release/1.0", "web")),
    ],
)
def test_resolve_branch_and_folder(ref, expected):
    from app.products.intake import GitHubRepo, _resolve

    with _fake_github({"main", "release/1.0"}) as c:
        got = _resolve(c, "https://api.github.com/repos/o/r", GitHubRepo("o", "r", ref))
    assert (got.ref, got.subdir) == expected


@pytest.mark.parametrize(
    ("kwargs", "ref", "message"),
    [
        ({"empty": True}, None, "This repository is empty"),
        ({}, "master", "Branch 'master' not found. Branches: dev, main."),
        ({"rate_limited": True}, None, "hourly download limit"),
    ],
)
def test_resolve_errors_are_clear(kwargs, ref, message):
    from app.products.intake import GitHubRepo, _resolve

    with _fake_github({"main", "dev"}, **kwargs) as c, pytest.raises(IntakeError, match=message):
        _resolve(c, "https://api.github.com/repos/o/r", GitHubRepo("o", "r", ref))


@pytest.mark.parametrize("url", REJECTED_URLS)
def test_parse_github_url_rejects(url):
    with pytest.raises(IntakeError):
        parse_github_url(url)

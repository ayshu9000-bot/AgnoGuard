"""Immutable identities: what exactly was tested."""

import hashlib
import os
import subprocess
from pathlib import Path



def file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def tree_digest(root: Path) -> str | None:
    """SHA-256 over every file's relative path and content. None when there is no source.
    Symlinks are recorded by their target and never followed."""
    if not root.is_dir():
        return None
    entries: list[str] = []
    for folder, dirs, files in os.walk(root):
        for name in files + [d for d in dirs if (Path(folder) / d).is_symlink()]:
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            content = "link:" + os.readlink(path) if path.is_symlink() else file_digest(path)
            entries.append(f"{relative}\0{content}")
    return hashlib.sha256("\n".join(sorted(entries)).encode("utf-8", "surrogateescape")).hexdigest()


def image_digest(*images: str) -> str | None:
    """The content id of the built image(s). None if Docker can't say, so nothing is assumed."""
    from .sandbox import docker  # late import: the sandbox service imports this module

    ids: list[str] = []
    for image in images:
        try:
            out = docker.run(["image", "inspect", "--format", "{{.Id}}", image], timeout=30)
        except (docker.DockerError, OSError, subprocess.TimeoutExpired):
            return None
        value = out.stdout.strip().removeprefix("sha256:")
        if out.returncode != 0 or len(value) != 64:
            return None
        ids.append(value)
    if not ids:
        return None
    return ids[0] if len(ids) == 1 else hashlib.sha256(":".join(ids).encode()).hexdigest()

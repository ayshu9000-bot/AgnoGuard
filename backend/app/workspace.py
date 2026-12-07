"""Per-product workspace directories.

Product source is kept in its own directory under data/workspaces/<product id>.
It is only read, never executed, by AgnoGuard.
"""

import re
import shutil
import stat
from pathlib import Path

from .config import settings

_ID = re.compile(r"^prd_[0-9a-f]{12}$")


def product_dir(product_id: str) -> Path:
    if not _ID.match(product_id):
        raise ValueError("Invalid product id")
    path = (settings.workspaces_dir / product_id).resolve()
    if settings.workspaces_dir.resolve() not in path.parents:
        raise ValueError("Invalid workspace path")
    return path


def reset_product_dir(product_id: str) -> Path:
    path = product_dir(product_id)
    remove_product_dir(product_id)
    path.mkdir(parents=True)
    return path


def _on_rm_error(func, path, _exc) -> None:
    # Read-only files (common in git checkouts) block deletion on Windows.
    Path(path).chmod(stat.S_IWRITE)
    func(path)


def remove_product_dir(product_id: str) -> None:
    path = product_dir(product_id)
    if path.exists():
        shutil.rmtree(path, onexc=_on_rm_error)

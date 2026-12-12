"""Which addresses AgnoGuard may send hand-made or intrusive requests to."""

from datetime import UTC, datetime
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import PentestEngagement, Product
from .security import User

_PORTS = {"http": 80, "https": 443}


def origin(url: str) -> tuple[str, str, int] | None:
    """(scheme, host, port), or None for anything that is not a plain http(s) URL."""
    try:
        parsed = urlparse(url.strip())
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in _PORTS or not parsed.hostname or parsed.username or parsed.password or "\\" in parsed.netloc:
        return None
    return parsed.scheme, parsed.hostname.lower().rstrip("."), port or _PORTS[parsed.scheme]


def registered_origins(db: Session, user: User) -> dict[tuple[str, str, int], bool]:
    """Origins this user may reach, each with True when it is a production system.
    They are: running sandboxes, authorized live URLs, and the operator's own allow list."""
    from .sandbox import service as sandbox_service  # late import: the sandbox depends on the models

    found: dict[tuple[str, str, int], bool] = {}

    def add(url: str | None, production: bool) -> None:
        if url and (key := origin(url)):
            found[key] = found.get(key, False) or production

    query = select(Product)
    if user.role != "admin":
        query = query.where(Product.organization_id == user.organization_id)
    for product in db.scalars(query):
        if product.target_url and product.target_authorized_at:
            add(product.target_url, product.target_environment == "production")
        if product.sandbox and product.sandbox.status == "running":
            add(product.sandbox.url, False)
            add(sandbox_service.backend_url(product), False)
    for url in settings.workbench_allowed_origins:
        add(url, False)
    return found


def active_engagement(db: Session, product_id: str, target_url: str) -> PentestEngagement | None:
    """An approved engagement covering this target right now. Killing it ends this at once."""
    wanted = origin(target_url)
    now = datetime.now(UTC)
    rows = db.scalars(select(PentestEngagement).where(PentestEngagement.product_id == product_id, PentestEngagement.status == "approved"))
    for row in rows:
        starts = row.starts_at if row.starts_at.tzinfo else row.starts_at.replace(tzinfo=UTC)
        ends = row.ends_at if row.ends_at.tzinfo else row.ends_at.replace(tzinfo=UTC)
        if wanted and origin(row.target_url) == wanted and starts <= now < ends:
            return row
    return None

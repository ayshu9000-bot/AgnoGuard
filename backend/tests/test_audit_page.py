import csv
import io
import secrets

from app import audit
from app.db import SessionLocal

from .conftest import signed_in


def _seed(tag: str) -> str:
    """A few entries with a unique tag in their targets, so tests find only their own."""
    with SessionLocal() as db:
        audit.record(db, "system", "sandbox.failed", "product", f"prd_{tag}", {"reason": "Build failed"})
        audit.record(db, "system", "testing.run.finished", "test_run", f"run_{tag}", {"status": "completed", "capability": "ui"})
        audit.record(db, "usr_nobody", "product.delete", "product", f"prd_{tag}b", {"note": "token=AKIAABCDEFGHIJKLMNOP and more"})
        audit.record(db, "system", "audit.test", "audit", f"x_{tag}", {"cell": "=HYPERLINK(\"http://example.com\")"})
    return tag


def test_only_admins_can_read_the_audit_log(client):
    viewer = signed_in(client, "viewer")
    assert viewer.get("/api/v1/audit").status_code == 403
    assert viewer.get("/api/v1/audit/export").status_code == 403
    assert client.get("/api/v1/audit").status_code == 200


def test_entries_are_structured_and_searchable(client):
    tag = _seed(secrets.token_hex(4))
    body = client.get("/api/v1/audit", params={"q": tag}).json()
    assert body["total"] == 4 and len(body["items"]) == 4
    failed = next(i for i in body["items"] if i["action"] == "sandbox.failed")
    assert failed["category"] == "sandbox" and failed["actor"] == {"id": "system", "name": "System", "email": None, "kind": "system"}
    assert failed["target"]["type"] == "product" and failed["details"] == {"reason": "Build failed"}
    assert {"sandbox", "testing", "product"} <= set(body["categories"])


def test_filters_by_category_and_source_and_pages(client):
    tag = _seed(secrets.token_hex(4))
    by_category = client.get("/api/v1/audit", params={"q": tag, "category": "testing"}).json()
    assert [i["action"] for i in by_category["items"]] == ["testing.run.finished"]
    people = client.get("/api/v1/audit", params={"q": tag, "source": "user"}).json()
    assert [i["actor"]["kind"] for i in people["items"]] == ["user"] and people["items"][0]["actor"]["name"] == "Deleted user"
    assert client.get("/api/v1/audit", params={"q": tag, "source": "system"}).json()["total"] == 3
    page2 = client.get("/api/v1/audit", params={"q": tag, "limit": 3, "offset": 3}).json()
    assert page2["total"] == 4 and len(page2["items"]) == 1
    assert client.get("/api/v1/audit", params={"source": "robots"}).status_code == 422
    assert client.get("/api/v1/audit", params={"since": "yesterday"}).status_code == 422


def test_a_search_for_percent_or_underscore_matches_them_literally(client):
    tag = _seed(secrets.token_hex(4))
    assert client.get("/api/v1/audit", params={"q": "%"}).json()["total"] == 0 or all("%" in str(i) for i in client.get("/api/v1/audit", params={"q": "%"}).json()["items"])
    assert client.get("/api/v1/audit", params={"q": f"prd_{tag}"}).json()["total"] == 2


def test_secrets_never_reach_the_page(client):
    tag = _seed(secrets.token_hex(4))
    items = client.get("/api/v1/audit", params={"q": f"prd_{tag}b"}).json()["items"]
    assert "AKIAABCDEFGHIJKLMNOP" not in str(items)


def test_export_is_a_safe_csv_with_the_same_filters_and_is_itself_recorded(client):
    tag = _seed(secrets.token_hex(4))
    r = client.get("/api/v1/audit/export", params={"q": tag})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0][:5] == ["When (UTC)", "Source", "Who", "Email", "Action"] and len(rows) == 5
    assert "AKIAABCDEFGHIJKLMNOP" not in r.text
    assert not any(cell.startswith("=") for row in rows for cell in row)  # nothing a spreadsheet would run
    assert client.get("/api/v1/audit", params={"q": "audit.export"}).json()["total"] >= 1

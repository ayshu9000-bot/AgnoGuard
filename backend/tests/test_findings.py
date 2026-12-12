"""Open findings and the cross-product run list come from stored runs, not from a fixed list."""

from .test_workflows import _insert_run, _product


def _mine(items, pid):
    return [i for i in items if i["productId"] == pid]


def test_findings_are_the_failed_results_of_the_latest_runs(client):
    assert client.get("/api/v1/findings").status_code == 200
    pid, aid = _product(client, "api")
    _insert_run(aid, pid, "api", "completed", [("passed", None), ("failed", "high"), ("failed", "low")])
    page = client.get("/api/v1/findings").json()
    mine = _mine(page["items"], pid)
    assert [f["severity"] for f in mine] == ["high", "low"]  # worst first
    assert page["total"] >= 2 and all(f["status"] == "open" for f in mine)

    _insert_run(aid, pid, "api", "completed", [("passed", None)])  # a newer run that is clean replaces it
    assert _mine(client.get("/api/v1/findings").json()["items"], pid) == []
    client.delete(f"/api/v1/products/{pid}")


def test_findings_can_be_limited_to_one_product_and_carry_their_proof(client):
    pid, aid = _product(client, "api")
    _insert_run(aid, pid, "api", "completed", [("failed", "high")])
    one = client.get(f"/api/v1/findings?productId={pid}").json()["items"]
    assert one and {f["productId"] for f in one} == {pid}
    assert {"runId", "capability", "description", "expected", "actual", "reproduction"} <= set(one[0])
    assert client.get("/api/v1/findings?productId=prd_000000000000").json() == {"items": [], "total": 0}
    client.delete(f"/api/v1/products/{pid}")


def test_a_run_that_did_not_finish_adds_no_findings(client):
    pid, aid = _product(client, "api")
    _insert_run(aid, pid, "api", "error", [("failed", "critical")])
    assert _mine(client.get("/api/v1/findings").json()["items"], pid) == []
    client.delete(f"/api/v1/products/{pid}")


def test_the_run_list_spans_products_and_filters_by_check(client):
    pid, aid = _product(client, "api,security")
    _insert_run(aid, pid, "api", "completed", [("passed", None)])
    _insert_run(aid, pid, "security", "completed", [("failed", "medium")])
    rows = [r for r in client.get("/api/v1/test-runs").json()["items"] if r["productId"] == pid]
    assert {r["capability"] for r in rows} == {"api", "security"} and all(r["productName"] for r in rows)
    only = [r for r in client.get("/api/v1/test-runs?capability=security").json()["items"] if r["productId"] == pid]
    assert [r["capability"] for r in only] == ["security"]
    assert client.get("/api/v1/test-runs?capability=nope").status_code == 422
    client.delete(f"/api/v1/products/{pid}")

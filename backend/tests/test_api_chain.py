import httpx

from app.testing.adapters import api_chain

SPEC = {
    "paths": {
        "/products": {"get": {}, "post": {}},
        "/products/{id}": {"get": {}, "delete": {}},
        "/health": {"get": {}},
        "/a/{x}/b/{id}": {"get": {}},
    }
}


def client(handler):
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_finds_only_get_list_and_item_pairs():
    chains = api_chain.find_chains(SPEC)
    assert [(c.list_path, c.item_path, c.param) for c in chains] == [("/products", "/products/{id}", "id")]


def test_no_paths_no_chains():
    assert api_chain.find_chains({}) == []


def chain():
    return api_chain.find_chains(SPEC)


def test_passes_when_the_item_matches_the_list():
    def h(req):
        if req.url.path == "/products":
            return httpx.Response(200, json={"items": [{"id": 7}]})
        return httpx.Response(200, json={"id": 7})

    [r] = api_chain.run_chains(client(h), "http://t", chain())
    assert r.status == "passed"


def test_fails_when_an_id_from_the_list_is_not_found():
    def h(req):
        return httpx.Response(200, json=[{"id": "a1"}]) if req.url.path == "/products" else httpx.Response(404)

    [r] = api_chain.run_chains(client(h), "http://t", chain())
    assert r.status == "failed" and r.actual == "404"


def test_fails_when_the_item_has_another_id():
    def h(req):
        return httpx.Response(200, json=[{"id": 1}]) if req.url.path == "/products" else httpx.Response(200, json={"id": 2})

    [r] = api_chain.run_chains(client(h), "http://t", chain())
    assert r.status == "failed" and r.code == "chain-mismatch"


def test_empty_list_is_skipped_never_passed():
    [r] = api_chain.run_chains(client(lambda req: httpx.Response(200, json=[])), "http://t", chain())
    assert r.status == "skipped"


def test_chain_results_use_the_status_names_the_summary_counts():
    # The adapter recounts passed / failed / errors over all results, chains included.
    def h(req):
        return httpx.Response(200, json=[{"id": 1}]) if req.url.path == "/products" else httpx.Response(404)

    results = api_chain.run_chains(client(h), "http://t", chain())
    assert {r.status for r in results} <= {"passed", "failed", "error", "skipped"}
    assert sum(r.status == "failed" for r in results) == 1


def test_only_get_is_ever_sent():
    seen = []

    def h(req):
        seen.append(req.method)
        return httpx.Response(200, json=[{"id": 1}])

    api_chain.run_chains(client(h), "http://t", chain())
    assert set(seen) == {"GET"}

from app.agents import AGENTS


def test_no_unimplemented_or_duplicate_agents():
    ids = [a.id for a in AGENTS]
    assert len(ids) == len(set(ids))
    assert all(a.built for a in AGENTS)
    for expected in ("recon-agent", "sqli-agent", "xss-agent", "idor-agent", "validator-agent"):
        assert expected in ids

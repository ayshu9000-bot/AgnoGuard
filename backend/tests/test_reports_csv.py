from types import SimpleNamespace

from app import reports


def test_qa_matrix_redacts_and_assigns_bug_ids(monkeypatch):
    fake_results = [
        SimpleNamespace(
            capability="security",
            name="Hardcoded key secret123",
            status="failed",
            severity="high",
            code="SEC-01",
            description="Found secret123 in config",
            expected="No secrets in code",
            actual="Found secret123",
            reproduction="Remove key",
            error=None,
        ),
        SimpleNamespace(
            capability="ui",
            name="Home page loads",
            status="passed",
            severity="low",
            code=None,
            description="Loaded in 200ms",
            expected=None,
            actual=None,
            reproduction=None,
            error=None,
        ),
    ]

    class FakeDB:
        def scalars(self, _stmt):
            return SimpleNamespace(all=lambda: fake_results)

    qm = reports._qa_matrix(FakeDB(), {"security": SimpleNamespace(id="run_1")}, ["secret123"])
    assert qm["total"] == 2
    assert len(qm["failedRows"]) == 1
    assert len(qm["passedRows"]) == 1
    assert qm["bugRows"][0][0] == "BUG-001"
    assert "secret123" not in qm["failedRows"][0][1]
    assert "secret123" not in qm["bugRows"][0][4]

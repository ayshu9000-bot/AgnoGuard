from app.testing.adapters.api_security_adapter import _get_paths
from app.testing.adapters.schemathesis_adapter import ApiTestOptions


def test_api_options_security_audit_default():
    opts = ApiTestOptions()
    assert opts.security_audit is True


def test_get_paths_extracts_routes():
    spec = {"paths": {"/users": {}, "/users/{id}": {}, "/health": {}}}
    assert _get_paths(spec) == ["/users", "/users/{id}", "/health"]

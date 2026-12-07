from fastapi import HTTPException

from app.api.workbench import JwtIn, audit_jwt, _validate_url


def test_validate_url_blocks_metadata():
    try:
        _validate_url("http://169.254.169.254/latest/meta-data")
        assert False, "Should block metadata IP"
    except HTTPException as exc:
        assert exc.status_code == 422


def test_jwt_audit_flags_missing_exp_and_alg_none():
    # {"alg":"none"}.{"sub":"123"}.
    res = audit_jwt(JwtIn(token="eyJhbGciOiJub25lIn0.eyJzdWIiOiIxMjMifQ."))
    assert res["header"]["alg"] == "none"
    assert any("none" in i["message"].lower() for i in res["issues"])
    assert any("exp" in i["message"].lower() for i in res["issues"])

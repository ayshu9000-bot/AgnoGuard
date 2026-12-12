import base64
import json

import pytest
from pydantic import SecretStr

from app.config import settings
from app.governance.passport import PassportSigningError, generate_release_passport, verify_release_passport
from app.governance.policy_engine import evaluate_release_policy
from .test_release_policy import _state


def _configure_keys(monkeypatch, keys: dict[str, bytes], active: str) -> None:
    encoded = {key_id: base64.b64encode(value).decode("ascii") for key_id, value in keys.items()}
    monkeypatch.setattr(settings, "passport_signing_keys", SecretStr(json.dumps(encoded)))
    monkeypatch.setattr(settings, "passport_signing_active_key_id", active)


def _issue(monkeypatch):
    state = _state()
    evaluation = evaluate_release_policy(state)
    return generate_release_passport(state, evaluation)


def test_valid_passport_verifies_and_binds_artifact_digest(monkeypatch):
    _configure_keys(monkeypatch, {"key-1": b"a" * 32}, "key-1")

    passport = _issue(monkeypatch)

    assert passport.signing_key_id == "key-1"
    assert verify_release_passport(passport) == (
        True,
        "Release Passport signature, key ID, and evidence chain root verified successfully.",
    )
    changed = passport.model_dump()
    changed["artifact_digest"] = "d" * 64
    assert verify_release_passport(changed)[0] is False


def test_modified_payload_and_invalid_signature_are_rejected(monkeypatch):
    _configure_keys(monkeypatch, {"key-1": b"a" * 32}, "key-1")
    passport = _issue(monkeypatch).model_dump()

    modified = dict(passport, product_name="Changed")
    assert verify_release_passport(modified)[0] is False
    invalid = dict(passport, signature="0" * 64)
    assert verify_release_passport(invalid)[0] is False


def test_missing_key_configuration_fails_signing_and_verification(monkeypatch):
    monkeypatch.setattr(settings, "passport_signing_keys", None)
    monkeypatch.setattr(settings, "passport_signing_active_key_id", "")
    state = _state()
    evaluation = evaluate_release_policy(state)

    with pytest.raises(PassportSigningError, match="not configured"):
        generate_release_passport(state, evaluation)
    assert verify_release_passport({"signing_key_id": "key-1", "signature": "0" * 64})[0] is False


def test_wrong_key_is_rejected(monkeypatch):
    _configure_keys(monkeypatch, {"key-1": b"a" * 32}, "key-1")
    passport = _issue(monkeypatch).model_dump()
    _configure_keys(monkeypatch, {"key-1": b"b" * 32}, "key-1")

    assert verify_release_passport(passport)[0] is False


def test_key_rotation_verifies_old_key_and_signs_with_new_key(monkeypatch):
    key1, key2 = b"a" * 32, b"b" * 32
    _configure_keys(monkeypatch, {"key-1": key1}, "key-1")
    old_passport = _issue(monkeypatch)

    _configure_keys(monkeypatch, {"key-1": key1, "key-2": key2}, "key-2")
    new_passport = _issue(monkeypatch)
    assert new_passport.signing_key_id == "key-2"
    assert verify_release_passport(old_passport)[0] is True
    assert verify_release_passport(new_passport)[0] is True

    _configure_keys(monkeypatch, {"key-2": key2}, "key-2")
    assert verify_release_passport(old_passport)[0] is False


def test_unversioned_legacy_passport_is_not_trusted(monkeypatch):
    _configure_keys(monkeypatch, {"key-1": b"a" * 32}, "key-1")
    assert verify_release_passport({"signature": "0" * 64, "verdict": "pass"}) == (
        False,
        "Passport is missing a trusted signing key ID.",
    )

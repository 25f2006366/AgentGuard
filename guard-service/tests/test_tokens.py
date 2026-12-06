"""Tests for signed permission passes and the issuance CLI."""

from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import jwt
import pytest

from tokens import (
    AUDIENCE,
    ISSUER,
    SecretMissingError,
    TokenExpiredError,
    TokenInvalidError,
    issue_pass,
    secret_from_env,
    verify_pass,
)


TEST_SECRET = "unit-test-only-secret-" + "a" * 48
ROOT = Path(__file__).resolve().parents[1]


def _claims(**overrides):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "agent-test",
        "iat": now,
        "exp": now + 3600,
        "max_spend": 2000,
        "allowed_actions": ["search", "pay"],
        "allowed_recipients": ["shop.example"],
    }
    claims.update(overrides)
    return claims


def _make_token(secret: str = TEST_SECRET, **overrides) -> str:
    return jwt.encode(_claims(**overrides), secret, algorithm="HS256")


def _b64decode(segment: str) -> bytes:
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _b64encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _run_cli(args: list[str], secret: str | None = TEST_SECRET):
    environment = os.environ.copy()
    if secret is None:
        environment.pop("GUARD_SECRET", None)
    else:
        environment["GUARD_SECRET"] = secret
    return subprocess.run(
        [sys.executable, str(ROOT / "issue_token.py"), *args],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_issue_and_verify_round_trip():
    token = issue_pass(
        TEST_SECRET,
        max_spend=2500,
        allowed_actions=["search", "pay", "search"],
        allowed_recipients=["shop.example"],
        expires_in_seconds=600,
        subject="agent-round-trip",
    )

    permission = verify_pass(token, TEST_SECRET)

    assert permission.max_spend == 2500
    assert permission.allowed_actions == frozenset({"search", "pay"})
    assert permission.allowed_recipients == frozenset({"shop.example"})
    assert permission.subject == "agent-round-trip"
    assert permission.kind == "signed"
    assert permission.expires_at > int(time.time())


def test_issued_token_has_expected_claims():
    token = issue_pass(
        TEST_SECRET,
        max_spend=2000,
        allowed_actions=["search", "pay"],
        allowed_recipients=["shop.example"],
        expires_in_seconds=600,
    )

    payload = jwt.decode(
        token,
        TEST_SECRET,
        algorithms=["HS256"],
        audience=AUDIENCE,
        issuer=ISSUER,
    )

    assert payload["iss"] == ISSUER
    assert payload["aud"] == AUDIENCE
    assert payload["max_spend"] == 2000
    assert payload["allowed_actions"] == ["search", "pay"]
    assert payload["allowed_recipients"] == ["shop.example"]
    assert payload["exp"] > payload["iat"]
    assert payload["jti"]


def test_expired_token_raises_expired_error():
    now = int(time.time())
    token = _make_token(iat=now - 7200, exp=now - 3600)

    with pytest.raises(TokenExpiredError):
        verify_pass(token, TEST_SECRET)


def test_tampered_payload_raises_invalid_error():
    token = issue_pass(
        TEST_SECRET,
        max_spend=2000,
        allowed_actions=["pay"],
        allowed_recipients=["shop.example"],
        expires_in_seconds=600,
    )
    header, payload_segment, signature = token.split(".")
    payload = json.loads(_b64decode(payload_segment))
    payload["max_spend"] = 999999
    tampered = ".".join(
        [
            header,
            _b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")),
            signature,
        ]
    )

    with pytest.raises(TokenInvalidError):
        verify_pass(tampered, TEST_SECRET)


def test_wrong_secret_raises_invalid_error():
    token = _make_token("a-different-secret-" + "b" * 48)

    with pytest.raises(TokenInvalidError):
        verify_pass(token, TEST_SECRET)


def test_wrong_algorithm_raises_invalid_error():
    token = jwt.encode(_claims(), TEST_SECRET, algorithm="HS512")

    with pytest.raises(TokenInvalidError):
        verify_pass(token, TEST_SECRET)


def test_wrong_audience_raises_invalid_error():
    token = _make_token(aud="some-other-service")

    with pytest.raises(TokenInvalidError):
        verify_pass(token, TEST_SECRET)


def test_wrong_issuer_raises_invalid_error():
    token = _make_token(iss="some-other-issuer")

    with pytest.raises(TokenInvalidError):
        verify_pass(token, TEST_SECRET)


def test_missing_required_claim_raises_invalid_error():
    claims = _claims()
    del claims["max_spend"]
    token = jwt.encode(claims, TEST_SECRET, algorithm="HS256")

    with pytest.raises(TokenInvalidError):
        verify_pass(token, TEST_SECRET)


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_spend": True},
        {"max_spend": -1},
        {"max_spend": "2000"},
        {"allowed_actions": "pay"},
        {"allowed_actions": []},
        {"allowed_actions": ["pay "]},
        {"allowed_recipients": []},
        {"allowed_recipients": [""]},
        {"sub": ""},
        {"iat": "now"},
        {"iat": 9999999999},
    ],
)
def test_invalid_claim_types_raise_invalid_error(overrides):
    token = _make_token(**overrides)

    with pytest.raises(TokenInvalidError):
        verify_pass(token, TEST_SECRET)


@pytest.mark.parametrize(
    "overrides",
    [
        {"max_spend": -1},
        {"max_spend": True},
        {"allowed_actions": []},
        {"allowed_actions": ["pay "]},
        {"allowed_recipients": []},
        {"expires_in_seconds": 0},
        {"expires_in_seconds": True},
        {"subject": ""},
    ],
)
def test_issue_rejects_bad_values(overrides):
    values = {
        "max_spend": 2000,
        "allowed_actions": ["pay"],
        "allowed_recipients": ["shop.example"],
        "expires_in_seconds": 600,
        "subject": "agent",
    }
    values.update(overrides)

    with pytest.raises(ValueError):
        issue_pass(TEST_SECRET, **values)


def test_secret_from_env(monkeypatch):
    monkeypatch.setenv("GUARD_SECRET", TEST_SECRET)
    assert secret_from_env() == TEST_SECRET

    monkeypatch.delenv("GUARD_SECRET", raising=False)
    with pytest.raises(SecretMissingError):
        secret_from_env()


def test_verify_rejects_empty_token_and_secret():
    with pytest.raises(TokenInvalidError):
        verify_pass("", TEST_SECRET)
    with pytest.raises(SecretMissingError):
        verify_pass(_make_token(), "")


def test_cli_issues_a_token_that_verifies():
    result = _run_cli(
        [
            "--max-spend",
            "2000",
            "--actions",
            "search,pay",
            "--recipients",
            "shop.example",
            "--expires-in",
            "600",
        ]
    )

    assert result.returncode == 0, result.stderr
    token = result.stdout.strip()
    permission = verify_pass(token, TEST_SECRET)
    assert permission.max_spend == 2000
    assert permission.allowed_actions == frozenset({"search", "pay"})


def test_cli_json_output():
    result = _run_cli(["--max-spend", "1500", "--json"])

    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert output["max_spend"] == 1500
    assert output["allowed_actions"] == ["search", "pay"]
    assert verify_pass(output["token"], TEST_SECRET).max_spend == 1500


def test_cli_requires_secret():
    result = _run_cli(["--max-spend", "2000"], secret=None)

    assert result.returncode != 0
    assert "GUARD_SECRET" in result.stderr

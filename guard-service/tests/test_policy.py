"""Unit tests for the policy engine and its boundary arithmetic."""

from __future__ import annotations

import time

import pytest

import policy
from tokens import issue_pass


TEST_SECRET = "unit-test-only-secret-" + "a" * 48


def signed(max_spend: int, **overrides):
    values = {
        "max_spend": max_spend,
        "allowed_actions": ["search", "pay"],
        "allowed_recipients": ["shop.example"],
        "expires_in_seconds": 600,
        "subject": "agent-test",
    }
    values.update(overrides)
    return issue_pass(TEST_SECRET, **values)


def test_demo_boundaries():
    assert policy.decide(
        token="demo", action="pay", amount=2000, to="shop.example"
    ).decision == "ALLOW"
    assert policy.decide(
        token="demo", action="pay", amount=2001, to="shop.example"
    ).decision == "ASK_HUMAN"
    assert policy.decide(
        token="demo", action="pay", amount=2500, to="shop.example"
    ).decision == "ASK_HUMAN"
    assert policy.decide(
        token="demo", action="pay", amount=2501, to="shop.example"
    ).decision == "BLOCK"


def test_demo_out_of_scope_action_and_recipient():
    action = policy.decide(
        token="demo", action="restricted", amount=500, to="shop.example"
    )
    recipient = policy.decide(
        token="demo", action="pay", amount=500, to="other.example"
    )

    assert action.decision == "BLOCK"
    assert recipient.decision == "BLOCK"


def test_signed_pass_boundaries():
    token = signed(2000)

    assert policy.decide(
        token=token, action="pay", amount=2000, to="shop.example"
    ).decision == "ALLOW"
    assert policy.decide(
        token=token, action="pay", amount=2001, to="shop.example"
    ).decision == "ASK_HUMAN"
    assert policy.decide(
        token=token, action="pay", amount=2500, to="shop.example"
    ).decision == "ASK_HUMAN"
    assert policy.decide(
        token=token, action="pay", amount=2501, to="shop.example"
    ).decision == "BLOCK"


def test_signed_pass_custom_limit():
    token = signed(4000)

    assert policy.decide(
        token=token, action="pay", amount=4000, to="shop.example"
    ).decision == "ALLOW"
    assert policy.decide(
        token=token, action="pay", amount=5000, to="shop.example"
    ).decision == "ASK_HUMAN"
    assert policy.decide(
        token=token, action="pay", amount=5001, to="shop.example"
    ).decision == "BLOCK"


def test_zero_spend_pass_has_no_overspend_band():
    token = signed(0)

    assert policy.decide(
        token=token, action="pay", amount=0, to="shop.example"
    ).decision == "ALLOW"
    blocked = policy.decide(
        token=token, action="pay", amount=1, to="shop.example"
    )
    assert blocked.decision == "BLOCK"
    assert "no overspend" in blocked.reason.lower()


def test_signed_pass_scope():
    token = signed(2000, allowed_actions=["pay"], allowed_recipients=["shop.example"])

    wrong_action = policy.decide(
        token=token, action="search", amount=100, to="shop.example"
    )
    wrong_recipient = policy.decide(
        token=token, action="pay", amount=100, to="other.example"
    )

    assert wrong_action.decision == "BLOCK"
    assert wrong_recipient.decision == "BLOCK"


def test_expired_signed_pass_blocks():
    token = issue_pass(
        TEST_SECRET,
        max_spend=2000,
        allowed_actions=["pay"],
        allowed_recipients=["shop.example"],
        expires_in_seconds=3600,
        now=time.time() - 7200,
    )

    result = policy.decide(
        token=token, action="pay", amount=500, to="shop.example"
    )

    assert result.decision == "BLOCK"
    assert "expired" in result.reason.lower()


def test_signed_pass_without_secret_blocks(monkeypatch):
    token = signed(2000)
    monkeypatch.delenv("GUARD_SECRET", raising=False)

    result = policy.decide(
        token=token, action="pay", amount=500, to="shop.example"
    )

    assert result.decision == "BLOCK"
    assert "not configured" in result.reason.lower()


def test_demo_pass_does_not_need_secret(monkeypatch):
    monkeypatch.delenv("GUARD_SECRET", raising=False)

    result = policy.decide(
        token="demo", action="pay", amount=500, to="shop.example"
    )

    assert result.decision == "ALLOW"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"token": None, "action": "pay", "amount": 500, "to": "shop.example"},
        {"token": "demo", "action": None, "amount": 500, "to": "shop.example"},
        {"token": "demo", "action": "pay", "amount": -1, "to": "shop.example"},
        {"token": "demo", "action": "pay", "amount": True, "to": "shop.example"},
        {"token": "demo", "action": "pay", "amount": 500, "to": None},
    ],
)
def test_invalid_input_fails_closed(kwargs):
    result = policy.decide(**kwargs)

    assert result.decision == "BLOCK"
    assert result.reason.startswith("Invalid request:")
    assert result.request_id


def test_reasons_are_clear_and_do_not_echo_tokens():
    allowed = policy.decide(
        token="demo", action="pay", amount=500, to="shop.example"
    )
    asked = policy.decide(
        token="demo", action="pay", amount=2300, to="shop.example"
    )

    assert "Within demo pass limit" in allowed.reason
    assert "15.0%" in asked.reason
    assert "human approval" in asked.reason.lower()
    assert "demo" not in asked.reason.lower().replace("demo pass", "")


def test_request_ids_are_unique():
    ids = {
        policy.decide(
            token="demo", action="pay", amount=500, to="shop.example"
        ).request_id
        for _ in range(50)
    }
    assert len(ids) == 50

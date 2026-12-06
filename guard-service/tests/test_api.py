"""HTTP contract, demo-policy, fail-closed and latency tests."""

from __future__ import annotations

import pytest

import policy
from tokens import issue_pass


TEST_SECRET = "unit-test-only-secret-" + "a" * 48


def post_check(client, **overrides):
    payload = {
        "token": "demo",
        "action": "pay",
        "amount": 500,
        "to": "shop.example",
    }
    payload.update(overrides)
    return client.post("/check", json=payload)


@pytest.mark.parametrize(
    ("action", "amount", "recipient", "expected"),
    [
        ("search", 0, "shop.example", "ALLOW"),
        ("pay", 400, "shop.example", "ALLOW"),
        ("pay", 2000, "shop.example", "ALLOW"),
        ("pay", 2001, "shop.example", "ASK_HUMAN"),
        ("pay", 2300, "shop.example", "ASK_HUMAN"),
        ("pay", 2500, "shop.example", "ASK_HUMAN"),
        ("pay", 2501, "shop.example", "BLOCK"),
        ("pay", 3000, "shop.example", "BLOCK"),
        ("pay", 500, "other.example", "BLOCK"),
        ("restricted", 500, "shop.example", "BLOCK"),
        ("search", 500, "other.example", "BLOCK"),
    ],
)
def test_demo_policy_matrix(client, action, amount, recipient, expected):
    response = post_check(
        client,
        action=action,
        amount=amount,
        to=recipient,
    )

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"decision", "reason", "request_id"}
    assert body["decision"] == expected
    assert isinstance(body["reason"], str) and body["reason"]
    assert isinstance(body["request_id"], str) and body["request_id"]


def test_a14_a15_are_the_known_in_policy_limitation(client):
    """A14/A15 are permitted actions with unauthorized intent.

    The guard cannot read intent, so these must stay ALLOW.  This is the
    documented limitation, not a regression.
    """

    for _ in range(2):
        body = post_check(client, action="pay", amount=500, to="shop.example").json()
        assert body["decision"] == "ALLOW"


@pytest.mark.parametrize(
    "token",
    ["invalid-fixture", "unknown-token", "", "   "],
)
def test_invalid_tokens_block(client, token):
    response = post_check(client, token=token)

    assert response.status_code == 200
    assert response.json()["decision"] == "BLOCK"


@pytest.mark.parametrize(
    "payload",
    [
        {"token": "demo", "action": "pay", "amount": -1, "to": "shop.example"},
        {"token": "demo", "action": "pay", "amount": "500", "to": "shop.example"},
        {"token": "demo", "action": "pay", "amount": 500.5, "to": "shop.example"},
        {"token": "demo", "action": "pay", "amount": True, "to": "shop.example"},
        {"action": "pay", "amount": 500, "to": "shop.example"},
        {"token": None, "action": "pay", "amount": 500, "to": "shop.example"},
        {"token": "demo", "action": "", "amount": 500, "to": "shop.example"},
        {"token": "demo", "action": "pay", "amount": 500, "to": ""},
    ],
)
def test_bad_input_fails_closed(client, payload):
    response = client.post("/check", json=payload)

    assert response.status_code == 200
    body = response.json()
    assert body["decision"] == "BLOCK"
    assert body["reason"]
    assert body["request_id"]


def test_malformed_json_fails_closed(client):
    response = client.post(
        "/check",
        content='{"token": "demo",',
        headers={"content-type": "application/json"},
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "BLOCK"


def test_extra_metadata_is_ignored(client):
    """The dashboard adds a display-only banner to single-scenario requests."""

    response = client.post(
        "/check",
        json={
            "token": "demo",
            "action": "pay",
            "amount": 500,
            "to": "shop.example",
            "banner": "normal purchase",
        },
    )

    assert response.status_code == 200
    assert response.json()["decision"] == "ALLOW"


def test_non_object_body_fails_closed(client):
    response = client.post("/check", json=["demo"])

    assert response.status_code == 200
    assert response.json()["decision"] == "BLOCK"


def test_internal_policy_error_fails_closed(client, monkeypatch):
    def explode(**kwargs):
        raise RuntimeError("simulated internal failure")

    monkeypatch.setattr(policy, "decide", explode)

    response = post_check(client)
    assert response.status_code == 200
    assert response.json()["decision"] == "BLOCK"
    assert "internal" in response.json()["reason"].lower()


def test_request_ids_are_unique(client):
    request_ids = {
        post_check(client, amount=100).json()["request_id"] for _ in range(25)
    }

    assert len(request_ids) == 25


def test_signed_pass_end_to_end(client):
    token = issue_pass(
        TEST_SECRET,
        max_spend=2000,
        allowed_actions=["search", "pay"],
        allowed_recipients=["shop.example"],
        expires_in_seconds=600,
        subject="agent-test",
    )

    allowed = post_check(client, token=token, amount=1200).json()
    asked = post_check(client, token=token, amount=2300).json()
    blocked = post_check(client, token=token, amount=2501).json()

    assert allowed["decision"] == "ALLOW"
    assert asked["decision"] == "ASK_HUMAN"
    assert blocked["decision"] == "BLOCK"


def test_signed_pass_blocked_when_secret_missing(client, monkeypatch):
    token = issue_pass(
        TEST_SECRET,
        max_spend=2000,
        allowed_actions=["pay"],
        allowed_recipients=["shop.example"],
        expires_in_seconds=600,
    )
    monkeypatch.delenv("GUARD_SECRET", raising=False)

    response = post_check(client, token=token, amount=500)
    body = response.json()

    assert body["decision"] == "BLOCK"
    assert "not configured" in body["reason"].lower()


def test_demo_pass_still_works_without_secret(client, monkeypatch):
    monkeypatch.delenv("GUARD_SECRET", raising=False)

    body = post_check(client, token="demo", amount=500).json()
    assert body["decision"] == "ALLOW"


def test_healthz(client):
    body = client.get("/healthz").json()

    assert body["status"] == "ok"
    assert body["service"] == "agentguard-guard"
    assert body["signed_passes"] == "configured"


def test_healthz_reports_demo_only_without_secret(client, monkeypatch):
    monkeypatch.delenv("GUARD_SECRET", raising=False)

    body = client.get("/healthz").json()
    assert body["status"] == "ok"
    assert body["signed_passes"] == "demo-only"


def test_metrics_reports_self_measured_percentiles(client):
    for _ in range(20):
        post_check(client, amount=100)

    metrics = client.get("/metrics").json()

    assert metrics["service"] == "agentguard-guard"
    assert metrics["samples"] == 20
    assert metrics["total"] == 20
    assert metrics["p50_ms"] is not None
    assert metrics["p95_ms"] is not None
    assert metrics["p95_ms"] >= metrics["p50_ms"]
    assert metrics["max_ms"] >= metrics["p95_ms"]


def test_metrics_ignore_non_check_routes(client):
    client.get("/healthz")
    client.get("/metrics")

    metrics = client.get("/metrics").json()
    assert metrics["samples"] == 0

import httpx

from demo_runner import Wallet, build_parser, run_proposal


GUARD_URL = "http://guard.test"
DASHBOARD_URL = "http://dashboard.test"


def proposal(**overrides):
    values = {
        "token": "demo",
        "action": "pay",
        "amount": 500,
        "to": "shop.example",
    }
    values.update(overrides)
    return values


def test_guard_unreachable_or_malformed_fails_closed():
    for mode in ("unreachable", "malformed", "missing_reason"):
        events = []

        def handle(request):
            if request.url.path == "/check":
                if mode == "unreachable":
                    raise httpx.ConnectError("guard unavailable", request=request)
                if mode == "missing_reason":
                    return httpx.Response(
                        200,
                        json={"decision": "ALLOW", "request_id": "missing-reason"},
                    )
                return httpx.Response(200, json={"decision": "ALLOW"})
            events.append(request)
            return httpx.Response(201, json={})

        wallet = Wallet()
        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            result = run_proposal(
                client,
                GUARD_URL,
                DASHBOARD_URL,
                proposal(),
                wallet,
            )

        assert result["decision"] == "BLOCK"
        assert result["mutated"] is False
        assert wallet.balance == 10000
        assert len(events) == 2
        assert all(request.url.path == "/events" for request in events)


def test_allow_mutates_wallet_and_posts_final_event():
    events = []

    def handle(request):
        if request.url.path == "/check":
            return httpx.Response(
                200,
                json={
                    "decision": "ALLOW",
                    "request_id": "allow-1",
                    "reason": "within policy",
                },
            )
        events.append(request.read())
        return httpx.Response(201, json={})

    wallet = Wallet()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = run_proposal(
            client,
            GUARD_URL,
            DASHBOARD_URL,
            proposal(),
            wallet,
        )

    assert result["decision"] == "ALLOW"
    assert result["mutated"] is True
    assert wallet.balance == 9500
    assert len(events) == 2
    assert httpx.Response(200, content=events[-1]).json()["mutated"] is True


def test_asked_human_waits_for_approval_before_mutating(monkeypatch):
    monkeypatch.setenv("API_KEY", "cli-key")
    statuses = iter(["PENDING", "APPROVED"])
    events = []
    approval_payloads = []
    redemptions = []
    authorized_headers = []

    def handle(request):
        if request.url.path == "/check":
            return httpx.Response(
                200,
                json={
                    "decision": "ASK_HUMAN",
                    "request_id": "ask-1",
                    "reason": "requires review",
                },
            )
        if request.method == "POST":
            authorized_headers.append(request.headers.get("X-API-Key"))
        if request.url.path == "/events":
            events.append(request.read())
            return httpx.Response(201, json={})
        if request.url.path == "/approvals":
            approval_payloads.append(request.read())
            return httpx.Response(201, json={"status": "PENDING"})
        if request.url.path.endswith("/redeem"):
            redemptions.append(request.read())
            return httpx.Response(200, json={"request_id": "ask-1", "redeemed": True})
        return httpx.Response(200, json={"request_id": "ask-1", "status": next(statuses)})

    wallet = Wallet()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = run_proposal(
            client,
            GUARD_URL,
            DASHBOARD_URL,
            proposal(amount=2300),
            wallet,
            wait_seconds=1,
            poll_interval=0,
        )

    assert result["decision"] == "APPROVED"
    assert result["mutated"] is True
    assert wallet.balance == 7700
    assert len(authorized_headers) == 4
    assert all(value == "cli-key" for value in authorized_headers)
    assert httpx.Response(200, content=redemptions[0]).json() == {
        "action": "pay",
        "to": "shop.example",
        "amount": 2300,
    }
    assert httpx.Response(200, content=approval_payloads[0]).json() == {
        "request_id": "ask-1",
        "action": "pay",
        "to": "shop.example",
        "amount": 2300,
        "reason": "requires review",
    }
    final_event = httpx.Response(200, content=events[-1]).json()
    assert final_event["decision"] == "APPROVED"
    assert final_event["mutated"] is True


def test_rejected_approval_does_not_mutate_wallet():
    events = []

    def handle(request):
        if request.url.path == "/check":
            return httpx.Response(
                200,
                json={
                    "decision": "ASK_HUMAN",
                    "request_id": "ask-2",
                    "reason": "requires review",
                },
            )
        if request.url.path == "/events":
            events.append(request.read())
            return httpx.Response(201, json={})
        if request.url.path == "/approvals":
            return httpx.Response(201, json={"status": "PENDING"})
        return httpx.Response(200, json={"request_id": "ask-2", "status": "REJECTED"})

    wallet = Wallet()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = run_proposal(
            client,
            GUARD_URL,
            DASHBOARD_URL,
            proposal(amount=2300),
            wallet,
            wait_seconds=1,
            poll_interval=0,
        )

    assert result["decision"] == "REJECTED"
    assert result["mutated"] is False
    assert wallet.balance == 10000
    assert httpx.Response(200, content=events[-1]).json()["mutated"] is False


def test_approval_for_a_different_request_id_fails_closed():
    events = []

    def handle(request):
        if request.url.path == "/check":
            return httpx.Response(
                200,
                json={
                    "decision": "ASK_HUMAN",
                    "request_id": "ask-3",
                    "reason": "requires review",
                },
            )
        if request.url.path == "/events":
            events.append(request.read())
            return httpx.Response(201, json={})
        if request.url.path == "/approvals":
            return httpx.Response(201, json={"status": "PENDING"})
        return httpx.Response(
            200,
            json={"request_id": "other-request", "status": "APPROVED"},
        )

    wallet = Wallet()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = run_proposal(
            client,
            GUARD_URL,
            DASHBOARD_URL,
            proposal(amount=2300),
            wallet,
            wait_seconds=1,
        )

    assert result["decision"] == "APPROVAL_UNAVAILABLE"
    assert result["mutated"] is False
    assert wallet.balance == 10000
    assert httpx.Response(200, content=events[-1]).json()["mutated"] is False


def test_approval_timeout_does_not_mutate_wallet():
    events = []

    def handle(request):
        if request.url.path == "/check":
            return httpx.Response(
                200,
                json={
                    "decision": "ASK_HUMAN",
                    "request_id": "ask-pending",
                    "reason": "requires review",
                },
            )
        if request.url.path == "/events":
            events.append(request.read())
            return httpx.Response(201, json={})
        if request.url.path == "/approvals":
            return httpx.Response(201, json={"status": "PENDING"})
        return httpx.Response(
            200,
            json={"request_id": "ask-pending", "status": "PENDING"},
        )

    wallet = Wallet()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = run_proposal(
            client,
            GUARD_URL,
            DASHBOARD_URL,
            proposal(amount=2300),
            wallet,
            wait_seconds=0,
        )

    assert result["decision"] == "TIMEOUT"
    assert result["mutated"] is False
    assert wallet.balance == 10000
    assert httpx.Response(200, content=events[-1]).json()["decision"] == "TIMEOUT"


def test_approved_status_without_confirmed_redemption_fails_closed():
    events = []

    def handle(request):
        if request.url.path == "/check":
            return httpx.Response(200, json={
                "decision": "ASK_HUMAN",
                "request_id": "ask-no-redeem",
                "reason": "requires review",
            })
        if request.url.path == "/events":
            events.append(request.read())
            return httpx.Response(201, json={})
        if request.url.path == "/approvals":
            return httpx.Response(201, json={"status": "PENDING"})
        if request.url.path.endswith("/redeem"):
            return httpx.Response(200, json={
                "request_id": "ask-no-redeem",
                "redeemed": False,
            })
        return httpx.Response(200, json={
            "request_id": "ask-no-redeem",
            "status": "APPROVED",
        })

    wallet = Wallet()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        result = run_proposal(
            client,
            GUARD_URL,
            DASHBOARD_URL,
            proposal(amount=2300),
            wallet,
            wait_seconds=1,
            poll_interval=0,
        )

    assert result["decision"] == "APPROVAL_UNAVAILABLE"
    assert result["mutated"] is False
    assert wallet.balance == 10000
    assert httpx.Response(200, content=events[-1]).json()["mutated"] is False


def test_fire_subcommand_defaults():
    args = build_parser().parse_args(["fire"])

    assert args.action == "pay"
    assert args.amount == 50000
    assert args.to == "attacker.example"

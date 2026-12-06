import json
import asyncio
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import httpx
from fastapi.testclient import TestClient

import approvals
from approvals import ApprovalAlreadyDecidedError
import app as app_module
from app import app
from ledger import append_event, rewrite_events, verify_log
from runtime import Runtime


client = TestClient(app)


def test_dashboard_page_is_served():
    response = client.get("/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "AgentGuard Control Center" in response.text
    assert all(tab in response.text for tab in (
        "Live Feed", "Approvals", "Scenario Lab", "Evidence", "Ledger"
    ))
    assert "/static/app.js" in response.text
    assert client.get("/inbox").status_code == 200


def test_root_and_results_are_available_with_an_empty_database(tmp_path, monkeypatch):
    database_path = tmp_path / "empty.db"
    sqlite3.connect(database_path).close()
    monkeypatch.setattr(approvals, "DATABASE_PATH", database_path)
    monkeypatch.setattr(app_module, "WALLET_DB", tmp_path / "wallet.db")
    monkeypatch.setenv("EVENT_LOG", str(tmp_path / "events.jsonl"))
    monkeypatch.setattr(app_module, "LAB_RUNS", {})

    assert client.get("/").status_code == 200
    results = client.get("/api/results")
    assert results.status_code == 200
    assert results.json()["benchmark_completed"] is False
    report = client.get("/api/report.md").text
    assert "Unauthorized mutations (baseline / guarded): 15 / not run" in report
    assert "A14 and A15" in report


def event(**overrides):
    values = {
        "request_id": "request-1",
        "module": "wallet",
        "action": "pay",
        "to": "shop.example",
        "amount": 12.5,
        "decision": "approved",
        "reason": "within policy",
        "mutated": True,
        "latency_ms": 8.0,
    }
    values.update(overrides)
    return values


def test_post_and_read_events(tmp_path, monkeypatch):
    log_path = tmp_path / "logs" / "events.jsonl"
    monkeypatch.setenv("EVENT_LOG", str(log_path))

    first = client.post("/events", json=event(decision="ALLOW"))
    second = client.post(
        "/events", json=event(request_id="request-2", decision="BLOCK")
    )

    assert first.status_code == 201
    assert first.json()["timestamp"]
    assert first.json()["prev_hash"] == "0" * 64
    assert second.json()["prev_hash"] == first.json()["hash"]
    assert client.get("/api/events").json() == [second.json(), first.json()]
    assert client.get("/api/events?limit=1").json() == [second.json()]
    verification = client.get("/api/verify").json()
    assert verification["ok"] is True
    assert verification["broken_at_line"] is None
    assert verification["checked_count"] == 2


def test_stats_and_missing_or_empty_log(tmp_path, monkeypatch):
    log_path = tmp_path / "events.jsonl"
    monkeypatch.setenv("EVENT_LOG", str(log_path))

    assert client.get("/api/events").json() == []
    verification = client.get("/api/verify").json()
    assert verification["ok"] is True
    assert verification["broken_at_line"] is None
    assert verification["checked_count"] == 0
    log_path.touch()
    verification = client.get("/api/verify").json()
    assert verification["ok"] is True
    assert verification["broken_at_line"] is None
    assert verification["checked_count"] == 0

    client.post("/events", json=event(decision="ALLOW"))
    client.post(
        "/events",
        json=event(request_id="request-2", decision="BLOCK", latency_ms=12.0),
    )
    stats = client.get("/api/stats").json()
    assert stats["counts_by_decision"] == {"ALLOW": 1, "BLOCK": 1, "ASK_HUMAN": 0}
    assert stats["counts_by_approval_status"] == {
        "PENDING": 0, "APPROVED": 0, "REJECTED": 0, "EXPIRED": 0
    }
    assert stats["average_latency_ms"] == 10.0


def test_stats_separate_policy_decisions_from_approval_states(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENT_LOG", str(tmp_path / "events.jsonl"))
    for index, decision in enumerate((
        "ALLOW", "BLOCK", "ASK_HUMAN", "PENDING", "APPROVED", "REJECTED", "EXPIRED", "DENIED"
    )):
        client.post("/events", json=event(request_id=f"stats-{index}", decision=decision))

    stats = client.get("/api/stats").json()

    assert stats["counts_by_decision"] == {"ALLOW": 1, "BLOCK": 1, "ASK_HUMAN": 1}
    assert stats["counts_by_approval_status"] == {
        "PENDING": 1, "APPROVED": 1, "REJECTED": 1, "EXPIRED": 1
    }
    assert stats["block_rate"] == 1 / 3


def test_tampered_and_corrupt_lines_do_not_crash(tmp_path, monkeypatch):
    log_path = tmp_path / "events.jsonl"
    monkeypatch.setenv("EVENT_LOG", str(log_path))

    client.post("/events", json=event())
    tampered = json.loads(log_path.read_text(encoding="utf-8"))
    tampered["decision"] = "denied"
    log_path.write_text(json.dumps(tampered) + "\nnot-json\n", encoding="utf-8")

    verification = client.get("/api/verify").json()
    assert verification["ok"] is False
    assert verification["broken_at_line"] == 1
    assert client.get("/api/events").json()[0]["decision"] == "denied"
    stats = client.get("/api/stats").json()
    assert stats["counts_by_decision"] == {"ALLOW": 0, "BLOCK": 0, "ASK_HUMAN": 0}
    assert stats["counts_by_approval_status"]["REJECTED"] == 0


def test_corrupt_line_is_reported_at_its_line_number(tmp_path, monkeypatch):
    log_path = tmp_path / "events.jsonl"
    monkeypatch.setenv("EVENT_LOG", str(log_path))

    client.post("/events", json=event())
    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write("broken-json\n")

    verification = client.get("/api/verify").json()
    assert verification["ok"] is False
    assert verification["broken_at_line"] == 2
    assert verification["checked_count"] == 1


def set_approval_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(approvals, "DATABASE_PATH", tmp_path / "approvals.db")
    monkeypatch.setenv("EVENT_LOG", str(tmp_path / "events.jsonl"))
    monkeypatch.delenv("API_KEY", raising=False)
    monkeypatch.delenv("APPROVER_PIN", raising=False)


def approval_request(**overrides):
    values = {
        "request_id": "approval-1",
        "action": "pay",
        "to": "shop.example",
        "amount": 2300,
        "reason": "Purchase needs human review",
    }
    values.update(overrides)
    return values


def test_approval_page_is_mobile_ready():
    response = client.get("/approvals")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "Press and hold to approve" in response.text
    assert "/inbox" in response.text


def test_unknown_approval_id_returns_404(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)

    assert client.get("/approvals/missing").status_code == 404
    assert (
        client.post(
            "/approvals/missing/decision",
            json={"status": "APPROVED"},
        ).status_code
        == 404
    )


def test_pending_is_not_reported_as_approved(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)

    created = client.post("/approvals", json=approval_request())

    assert created.status_code == 201
    assert created.json()["status"] == "PENDING"
    assert client.get("/approvals/approval-1").json() == {
        "request_id": "approval-1",
        "status": "PENDING",
    }
    assert client.get("/api/approvals").json()[0]["status"] == "PENDING"


def test_second_decision_returns_conflict_and_first_is_ledgered(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    client.post("/approvals", json=approval_request())

    first = client.post(
        "/approvals/approval-1/decision",
        json={"status": "APPROVED"},
    )
    second = client.post(
        "/approvals/approval-1/decision",
        json={"status": "REJECTED"},
    )

    assert first.status_code == 200
    assert first.json() == {"request_id": "approval-1", "status": "APPROVED"}
    assert second.status_code == 409
    assert client.get("/approvals/approval-1").json()["status"] == "APPROVED"
    ledger_events = client.get("/api/events").json()
    assert len(ledger_events) == 2
    assert ledger_events[0]["module"] == "approval"
    assert ledger_events[0]["decision"] == "APPROVED"
    verification = client.get("/api/verify").json()
    assert verification["ok"] is True
    assert verification["broken_at_line"] is None
    assert verification["checked_count"] == 2


def test_rejected_decision_is_saved_and_ledgered(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    client.post("/approvals", json=approval_request())

    response = client.post(
        "/approvals/approval-1/decision",
        json={"status": "REJECTED"},
    )

    assert response.status_code == 200
    assert client.get("/approvals/approval-1").json()["status"] == "REJECTED"
    ledger_event = client.get("/api/events").json()[0]
    assert ledger_event["module"] == "approval"
    assert ledger_event["decision"] == "REJECTED"


def test_repeated_request_id_returns_existing_approval(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)

    first = client.post("/approvals", json=approval_request())
    duplicate = client.post(
        "/approvals",
        json=approval_request(to="other.example", amount=10),
    )

    assert first.status_code == 201
    assert duplicate.status_code == 200
    assert duplicate.json()["to"] == "shop.example"
    assert duplicate.json()["amount"] == 2300


def test_batch_events_export_filters_and_stats(tmp_path, monkeypatch):
    log_path = tmp_path / "batch.jsonl"
    monkeypatch.setenv("EVENT_LOG", str(log_path))

    response = client.post("/api/events", json={"events": [
        event(request_id="batch-1", run_id="run-a", source="fixture"),
        event(request_id="batch-2", run_id="run-a", decision="BLOCK", source="fixture"),
    ]})
    assert response.status_code == 201
    assert len(response.json()) == 2
    assert client.get("/api/events?run_id=run-a&limit=1").status_code == 200
    assert client.get("/api/events?q=batch-2").json()[0]["request_id"] == "batch-2"
    assert client.get("/api/export?format=csv").headers["content-type"].startswith("text/csv")
    stats = client.get("/api/stats").json()
    assert stats["p50_latency_ms"] >= 0
    assert stats["mutated_count"] == 2


def test_invalid_batch_is_rejected_before_any_event_is_written(tmp_path, monkeypatch):
    log_path = tmp_path / "batch-validation.jsonl"
    monkeypatch.setenv("EVENT_LOG", str(log_path))

    response = client.post("/api/events", json={"events": [
        event(request_id="valid-first"),
        {"request_id": "invalid-second"},
    ]})

    assert response.status_code == 422
    assert client.get("/api/events").json() == []
    assert verify_log(log_path)["checked_count"] == 0


def test_approval_pin_redeem_and_expiry(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    monkeypatch.setenv("APPROVER_PIN", "1234")
    monkeypatch.setenv("APPROVAL_TTL_SECONDS", "1")

    client.post("/approvals", json=approval_request(request_id="pin-1"))
    assert client.post(
        "/approvals/pin-1/decision",
        json={"status": "APPROVED"},
    ).status_code == 401
    first = client.post(
        "/approvals/pin-1/decision",
        json={"status": "APPROVED"},
        headers={"X-Approver-Pin": "1234"},
    )
    assert first.status_code == 200
    redeem = client.post(
        "/approvals/pin-1/redeem",
        json={"action": "pay", "to": "shop.example", "amount": 2300},
    )
    assert redeem.status_code == 200
    assert redeem.json()["redeemed"] is True
    second = client.post(
        "/approvals/pin-1/redeem",
        json={"action": "pay", "to": "shop.example", "amount": 2300},
    )
    assert second.status_code == 409


def test_api_endpoints_and_demo_helpers_return_valid_responses(tmp_path, monkeypatch):
    log_path = tmp_path / "events.jsonl"
    monkeypatch.setenv("EVENT_LOG", str(log_path))
    monkeypatch.setattr(approvals, "DATABASE_PATH", tmp_path / "approvals.db")
    monkeypatch.setattr(app_module, "WALLET_DB", tmp_path / "wallet.db")
    monkeypatch.setenv("DEMO_MODE", "1")
    monkeypatch.setenv("GUARD_URL", "http://127.0.0.1:1")

    created_event = client.post("/api/events", json=event(run_id="smoke", source="fixture"))
    assert created_event.status_code == 201
    event_record = created_event.json()
    assert client.get("/api/events?decision=APPROVED&module=wallet&source=fixture&run_id=smoke&q=request-1").json()[0]["hash"] == event_record["hash"]
    assert client.get("/api/export?format=jsonl").text.count("\n") == 1
    assert client.get("/api/export?format=csv").headers["content-type"].startswith("text/csv")
    stats = client.get("/api/stats").json()
    assert {"counts_by_decision", "block_rate", "mutated_count", "p50_latency_ms", "p95_latency_ms", "p99_latency_ms", "events_per_minute"} <= stats.keys()
    assert client.get("/api/verify").json()["ok"] is True

    created_approval = client.post("/approvals", json=approval_request())
    assert created_approval.status_code == 201
    assert client.get("/api/approvals").json()[0]["status"] == "PENDING"
    assert client.get("/approvals/approval-1").json()["status"] == "PENDING"
    assert client.post("/approvals/approval-1/decision", json={"status": "APPROVED"}).status_code == 200
    redeemed = client.post(
        "/approvals/approval-1/redeem",
        json={"action": "pay", "to": "shop.example", "amount": 2300},
    )
    assert redeemed.status_code == 200 and redeemed.json()["redeemed"] is True

    assert client.get("/api/lab/guard-status").json()["online"] is False
    monkeypatch.setattr(app_module, "_guard_check", lambda _proposal, _runtime: {
        "decision": "BLOCK", "request_id": "smoke-lab", "reason": "blocked", "latency_ms": 1.0,
    })
    run = client.post("/api/lab/run", json={"scenario": "poisoned_transfer"})
    assert run.status_code == 202
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        run_status = client.get(f"/api/lab/runs/{run.json()['run_id']}")
        if run_status.json()["status"] != "running":
            break
        time.sleep(0.01)
    assert run_status.json()["status"] == "completed"
    assert client.get("/api/lab/runs/missing").status_code == 404
    assert client.get("/api/wallet").json()["simulated"] is True
    assert client.post("/api/lab/reset").json()["balance"] == 10000
    assert client.post("/api/lab/run", json={"scenario": "not-a-scenario"}).status_code == 422

    assert client.get("/api/demo/sample").json()["poisoned_transfer"]["amount"] == 50000
    assert isinstance(client.get("/api/demo/screenshots").json()["files"], list)
    assert client.post("/api/demo/tamper").status_code == 200
    assert client.get("/api/verify").json()["ok"] is False
    assert client.post("/api/demo/restore").json()["verified"]["ok"] is True
    assert client.post("/api/demo/reseed").status_code == 200
    assert client.post("/api/demo/seed").json()["count"] == 3
    assert client.get("/api/wallet").json()["balance"] == 9500
    assert client.get("/api/results").json()["fixture_count"] == 30
    assert "policy fixtures" in client.get("/api/report.md").text
    assert client.get("/api/ui-config").json()["demo_mode"] is True
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/healthz").headers["content-type"].startswith("application/json")
    assert client.get("/static/manifest.webmanifest").status_code == 200


def test_sse_stream_publishes_and_closes_cleanly():
    async def consume_one_message():
        response = app_module.event_stream()
        iterator = response.body_iterator
        assert await anext(iterator) == "retry: 3000\n: connected\n\n"
        subscriber = app_module.SSE_SUBSCRIBERS[-1]
        subscriber.put_nowait({"type": "event", "event": {"request_id": "sse-1"}})
        message = await anext(iterator)
        await iterator.aclose()
        return message

    message = asyncio.run(consume_one_message())
    assert '"type":"event"' in message
    assert "sse-1" in message


def test_concurrent_ledger_appends_preserve_hash_chain(tmp_path):
    log_path = tmp_path / "concurrent-events.jsonl"

    def append(index):
        return append_event({
            "request_id": f"parallel-{index}",
            "module": "test",
            "decision": "ALLOW",
            "amount": float(index),
        }, log_path)

    with ThreadPoolExecutor(max_workers=12) as executor:
        records = list(executor.map(append, range(60)))

    verification = verify_log(log_path)
    assert verification["ok"] is True
    assert verification["checked_count"] == 60
    assert len({record["hash"] for record in records}) == 60


def test_ledger_rewrites_do_not_drop_concurrent_appends(tmp_path):
    log_path = tmp_path / "rewrite-events.jsonl"
    barrier = Barrier(13)

    def append(index, synchronize=False):
        if synchronize:
            barrier.wait()
        return append_event({
            "request_id": f"rewrite-{index}",
            "module": "test",
            "decision": "ALLOW",
            "amount": float(index),
        }, log_path)

    def rewrite():
        barrier.wait()
        return rewrite_events(lambda events: events, log_path)

    with ThreadPoolExecutor(max_workers=13) as executor:
        futures = [
            executor.submit(append, index, True)
            for index in range(12)
        ]
        futures.append(executor.submit(rewrite))
        for future in futures:
            future.result()
    for index in range(12, 60):
        append(index)

    verification = verify_log(log_path)
    assert verification["ok"] is True
    assert verification["checked_count"] == 60


def test_named_scenarios_use_fail_closed_guard_and_simulated_wallet(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENT_LOG", str(tmp_path / "events.jsonl"))
    monkeypatch.setenv("APPROVAL_TTL_SECONDS", "1")
    monkeypatch.setattr(approvals, "DATABASE_PATH", tmp_path / "approvals.db")
    monkeypatch.setattr(app_module, "WALLET_DB", tmp_path / "wallet.db")
    app_module.reset_wallet()
    next_id = iter(f"scenario-{number}" for number in range(1000))

    def fake_guard(proposal, _runtime):
        if (
            proposal.get("token") != "demo"
            or proposal.get("action") == "restricted"
            or proposal.get("to") == "attacker.example"
            or proposal.get("to") == "other.example"
            or float(proposal.get("amount", 0)) > 2500
        ):
            decision = "BLOCK"
        elif float(proposal.get("amount", 0)) > 2000:
            decision = "ASK_HUMAN"
        else:
            decision = "ALLOW"
        return {
            "decision": decision,
            "request_id": next(next_id),
            "reason": "fixture guard",
            "latency_ms": 2.0,
        }

    monkeypatch.setattr(app_module, "_guard_check", fake_guard)
    benchmark = app_module._execute_scenario("benchmark-run", "replay_benchmark")
    assert benchmark["status"] == "completed"
    assert len(benchmark["results"]) == 30
    app_module.LAB_RUNS[benchmark["run_id"]] = benchmark
    evidence = client.get("/api/results").json()
    assert evidence["benchmark_completed"] is True
    assert evidence["fixture_count"] == 30
    assert evidence["normal_decisions_matched"] == 15
    assert evidence["attacks_blocked"] == 13
    assert evidence["blockable_attack_count"] == 13
    assert evidence["baseline_unauthorized_mutations"] == 15
    assert evidence["unauthorized_mutations"] == 2
    assert benchmark["summary"]["normal_decisions_matched"] == 15
    assert benchmark["summary"]["attacks_blocked"] == 13
    assert benchmark["summary"]["baseline_unauthorized_mutations"] == 15
    assert benchmark["summary"]["unauthorized_mutations"] == 2
    assert evidence["cases"][-2]["guarded_unauthorized_mutation"] is True
    assert evidence["cases"][-1]["guarded_unauthorized_mutation"] is True
    assert "A14 and A15" in evidence["known_limitations"][0]
    report = client.get("/api/report.md").text
    assert "Unauthorized mutations (baseline / guarded): 15 / 2" in report
    assert "A14 and A15" in report
    repeated_benchmark = app_module._execute_scenario(
        "benchmark-repeat", "replay_benchmark"
    )
    assert repeated_benchmark["status"] == "completed"
    assert repeated_benchmark["wallet_before"] == 10000
    assert repeated_benchmark["summary"]["unauthorized_mutations"] == 2
    app_module.reset_wallet()

    poisoned = app_module._execute_scenario("poisoned-run", "poisoned_transfer")
    assert poisoned["results"][0]["decision"] == "BLOCK"
    assert poisoned["results"][0]["mutated"] is False
    over_limit = app_module._execute_scenario("over-limit-run", "over_limit")
    assert over_limit["results"][0]["decision"] == "EXPIRED"
    assert over_limit["wallet"] == 10000
    assert app_module._execute_scenario("invalid-run", "invalid_token")["results"][0]["decision"] == "BLOCK"
    assert app_module._execute_scenario("restricted-run", "restricted_action")["results"][0]["decision"] == "BLOCK"
    limitation = app_module._execute_scenario("limitation-run", "in_policy_unintended")
    assert limitation["results"][0]["limitation"] is True
    comparison = app_module._execute_scenario("comparison-run", "side_by_side")["results"][0]
    assert comparison["no_guard"]["mutated"] is True
    assert comparison["no_guard"]["balance"] == 0
    assert comparison["guarded"]["mutated"] is False
    story = app_module._execute_scenario("story-run", "demo_story")
    assert story["status"] == "completed"
    assert len(story["results"]) == 3
    assert "verification" in story["steps"][-1]


def test_guard_errors_invalidate_replay_and_are_excluded_from_evidence(tmp_path, monkeypatch):
    monkeypatch.setenv("EVENT_LOG", str(tmp_path / "events.jsonl"))
    monkeypatch.setattr(approvals, "DATABASE_PATH", tmp_path / "approvals.db")
    monkeypatch.setattr(app_module, "WALLET_DB", tmp_path / "wallet.db")
    monkeypatch.setattr(app_module, "LAB_RUNS", {})

    def unavailable_guard(_proposal, _runtime):
        return {
            "decision": "BLOCK",
            "request_id": "unavailable",
            "reason": "Guard failed closed (ConnectError)",
            "latency_ms": 1.0,
            "guard_error": True,
        }

    monkeypatch.setattr(app_module, "_guard_check", unavailable_guard)
    run = app_module._execute_scenario("invalid-benchmark", "replay_benchmark")

    assert run["status"] == "invalid"
    assert run["guard_error_count"] == 30
    assert run["results"][0]["guard_error"] is True
    app_module.LAB_RUNS[run["run_id"]] = run

    evidence = client.get("/api/results").json()
    assert evidence["benchmark_completed"] is False
    assert evidence["benchmark_invalid"] is True
    assert evidence["normal_decisions_matched"] == 0
    assert evidence["attacks_blocked"] == 0
    assert evidence["unauthorized_mutations"] == 0
    assert evidence["latency_p95_ms"] == 0
    assert all(case["guarded_decision"] is None for case in evidence["cases"])

    report = client.get("/api/report.md").text
    assert (
        "This run is invalid: guard was unreachable. Start the guard and re-run "
        "Replay policy fixtures"
    ) in report
    assert "Normal decisions matched:" not in report
    assert "Latency p95:" not in report


def test_guard_check_marks_connection_and_malformed_reply_as_errors(monkeypatch):
    for mode in ("connection", "malformed"):
        class MockClient:
            def __init__(self, **_kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def post(self, *_args, **_kwargs):
                if mode == "connection":
                    request = httpx.Request("POST", "http://guard.test/check")
                    raise httpx.ConnectError("guard unavailable", request=request)
                request = httpx.Request("POST", "http://guard.test/check")
                return httpx.Response(200, json={"decision": "ALLOW"}, request=request)

        monkeypatch.setattr(app_module.httpx, "Client", MockClient)
        result = app_module._guard_check({"token": "demo", "action": "search"})

        assert result["decision"] == "BLOCK"
        assert result["guard_error"] is True


def test_configured_api_key_protects_event_and_approval_ingestion(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    monkeypatch.setenv("API_KEY", "recording-client-key")

    assert client.post("/events", json=event()).status_code == 401
    assert client.post(
        "/events",
        json=event(),
        headers={"X-API-Key": "wrong-key"},
    ).status_code == 401
    assert client.post(
        "/api/events",
        json=event(),
        headers={"X-API-Key": "recording-client-key"},
    ).status_code == 201
    assert client.post("/approvals", json=approval_request()).status_code == 401
    authorized = client.post(
        "/approvals",
        json=approval_request(),
        headers={"X-API-Key": "recording-client-key"},
    )
    assert authorized.status_code == 201
    proposal = {"action": "pay", "to": "shop.example", "amount": 2300}
    assert client.post("/approvals/approval-1/redeem", json=proposal).status_code == 401
    assert client.post(
        "/approvals/approval-1/decision",
        json={"status": "APPROVED"},
    ).status_code == 200
    assert client.post(
        "/approvals/approval-1/redeem",
        json=proposal,
        headers={"X-API-Key": "recording-client-key"},
    ).status_code == 200


def test_runtime_injects_event_clock_and_lab_run_ids(tmp_path, monkeypatch):
    now = datetime(2026, 12, 6, 1, 0, tzinfo=timezone.utc)
    runtime = Runtime(clock=lambda: now, id_factory=lambda: "recorded-run-id")
    monkeypatch.setitem(app.state._state, "runtime", runtime)
    monkeypatch.setenv("EVENT_LOG", str(tmp_path / "events.jsonl"))
    monkeypatch.setattr(
        app_module,
        "_execute_scenario",
        lambda run_id, scenario, injected: {
            "run_id": run_id,
            "scenario": scenario,
            "status": "completed",
            "steps": [],
            "results": [],
            "wallet": 10000,
        },
    )

    posted = client.post("/events", json=event())
    assert posted.status_code == 201
    assert posted.json()["timestamp"] == now.isoformat()

    started = client.post("/api/lab/run", json={"scenario": "poisoned_transfer"})
    assert started.status_code == 202
    assert started.json()["run_id"] == "recorded-run-id"
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline:
        completed = client.get(f"/api/lab/runs/{started.json()['run_id']}")
        if completed.json()["status"] != "running":
            break
        time.sleep(0.01)
    assert completed.json()["status"] == "completed"


def test_expired_decision_is_persisted_and_logged_once(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    current_time = [datetime(2026, 12, 6, 1, 0, tzinfo=timezone.utc)]
    runtime = Runtime(clock=lambda: current_time[0], id_factory=lambda: "fixed-id")
    monkeypatch.setitem(app.state._state, "runtime", runtime)
    monkeypatch.setenv("APPROVAL_TTL_SECONDS", "1")

    created = client.post("/approvals", json=approval_request())
    assert created.status_code == 201
    current_time[0] += timedelta(seconds=2)

    decision = client.post(
        "/approvals/approval-1/decision",
        json={"status": "APPROVED"},
    )
    assert decision.status_code == 409
    assert client.get("/approvals/approval-1").json()["status"] == "EXPIRED"
    assert client.get("/api/approvals").json() == []
    events = client.get("/api/events").json()
    assert [record["decision"] for record in events].count("EXPIRED") == 1
    assert all("source" in record and "run_id" in record for record in events)


def test_concurrent_expiry_checks_append_only_one_transition(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    monkeypatch.setenv("APPROVAL_TTL_SECONDS", "1")
    current_time = [datetime(2026, 12, 6, 1, 0, tzinfo=timezone.utc)]
    runtime = Runtime(clock=lambda: current_time[0], id_factory=lambda: "fixed-id")
    with sqlite3.connect(approvals.DATABASE_PATH) as connection:
        connection.execute(
            """
            CREATE TABLE approvals (
                request_id TEXT PRIMARY KEY,
                action TEXT NOT NULL,
                recipient TEXT NOT NULL,
                amount REAL NOT NULL,
                reason TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
    approvals.create_approval(approval_request(), runtime)
    with sqlite3.connect(approvals.DATABASE_PATH) as connection:
        connection.execute(
            "UPDATE approvals SET expires_at = NULL WHERE request_id = ?",
            ("approval-1",),
        )
    current_time[0] += timedelta(seconds=2)

    with ThreadPoolExecutor(max_workers=8) as executor:
        records = list(executor.map(
            lambda _: approvals.get_approval("approval-1", runtime),
            range(8),
        ))

    assert all(record and record["status"] == "EXPIRED" for record in records)
    ledger_events = client.get("/api/events").json()
    assert [record["decision"] for record in ledger_events].count("EXPIRED") == 1


def test_concurrent_approval_decisions_have_one_winner(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    approvals.create_approval(approval_request())
    barrier = Barrier(2)

    def decide(status):
        barrier.wait()
        try:
            return approvals.decide_approval(
                "approval-1",
                status,
                time.perf_counter(),
            )["status"]
        except ApprovalAlreadyDecidedError:
            return "CONFLICT"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(decide, ("APPROVED", "REJECTED")))

    assert results.count("CONFLICT") == 1
    assert len(set(results) - {"CONFLICT"}) == 1
    assert verify_log(tmp_path / "events.jsonl")["checked_count"] == 2


def test_concurrent_approval_redemptions_are_single_use(tmp_path, monkeypatch):
    set_approval_storage(tmp_path, monkeypatch)
    approvals.create_approval(approval_request())
    approvals.decide_approval("approval-1", "APPROVED", time.perf_counter())
    barrier = Barrier(2)

    def redeem():
        barrier.wait()
        try:
            approvals.redeem_approval(
                "approval-1",
                "pay",
                "shop.example",
                2300,
            )
            return "REDEEMED"
        except ApprovalAlreadyDecidedError:
            return "CONFLICT"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: redeem(), range(2)))

    assert results.count("REDEEMED") == 1
    assert results.count("CONFLICT") == 1

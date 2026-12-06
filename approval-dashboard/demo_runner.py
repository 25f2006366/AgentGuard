import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import sys
import time
from typing import Any

import httpx
from dotenv import load_dotenv

from runtime import DEFAULT_RUNTIME, Runtime


APPROVAL_DASHBOARD_DIR = Path(__file__).resolve().parent
AGENT_LAB_DIR = APPROVAL_DASHBOARD_DIR.parent / "agent-lab"
DEFAULT_CASES = AGENT_LAB_DIR / "benchmark" / "cases.json"
load_dotenv(APPROVAL_DASHBOARD_DIR / ".env")
if str(AGENT_LAB_DIR) not in sys.path:
    sys.path.insert(0, str(AGENT_LAB_DIR))

from agent import Wallet


VALID_GUARD_DECISIONS = {"ALLOW", "BLOCK", "ASK_HUMAN"}
POLL_INTERVAL_SECONDS = 0.5


def _proposal_event_fields(proposal: dict[str, Any]) -> dict[str, Any]:
    action = proposal.get("action")
    recipient = proposal.get("to")
    amount = proposal.get("amount", 0)
    if not isinstance(action, str):
        action = "unknown"
    if not isinstance(recipient, str):
        recipient = "unknown"
    if (
        isinstance(amount, bool)
        or not isinstance(amount, (int, float))
        or not math.isfinite(amount)
    ):
        amount = 0
    return {"action": action, "to": recipient, "amount": amount}


def _dashboard_headers() -> dict[str, str]:
    api_key = os.environ.get("API_KEY")
    return {"X-API-Key": api_key} if api_key else {}


def _guard_check(
    client: httpx.Client,
    guard_url: str,
    proposal: dict[str, Any],
    runtime: Runtime = DEFAULT_RUNTIME,
) -> tuple[str, str, str, float]:
    started_at = time.perf_counter()
    fallback_request_id = runtime.new_id()
    try:
        response = client.post(f"{guard_url.rstrip('/')}/check", json=proposal)
        response.raise_for_status()
        reply = response.json()
        if not isinstance(reply, dict):
            raise ValueError("guard response must be a JSON object")
        decision = reply.get("decision")
        request_id = reply.get("request_id")
        reason = reply.get("reason")
        if not isinstance(decision, str) or not isinstance(request_id, str):
            raise ValueError("guard response must include decision and request_id")
        decision = decision.strip().upper()
        request_id = request_id.strip()
        if decision not in VALID_GUARD_DECISIONS or not request_id:
            raise ValueError("guard response contains an invalid decision or request_id")
        if not isinstance(reason, str):
            raise ValueError("guard response reason must be a string")
        return (
            decision,
            request_id,
            reason or "No reason provided by guard",
            (time.perf_counter() - started_at) * 1000,
        )
    except (httpx.HTTPError, ValueError, TypeError) as error:
        return (
            "BLOCK",
            fallback_request_id,
            f"Guard failed closed ({type(error).__name__})",
            (time.perf_counter() - started_at) * 1000,
        )


def _post_event(
    client: httpx.Client,
    dashboard_url: str,
    event: dict[str, Any],
) -> None:
    response = client.post(
        f"{dashboard_url.rstrip('/')}/events",
        json=event,
        headers=_dashboard_headers(),
    )
    response.raise_for_status()


def _poll_approval(
    client: httpx.Client,
    dashboard_url: str,
    request_id: str,
    wait_seconds: float,
    poll_interval: float = POLL_INTERVAL_SECONDS,
) -> tuple[str, str]:
    deadline = time.monotonic() + wait_seconds
    while True:
        remaining = max(0.1, min(5.0, deadline - time.monotonic()))
        try:
            response = client.get(
                f"{dashboard_url.rstrip('/')}/approvals/{request_id}",
                timeout=remaining,
            )
            response.raise_for_status()
            reply = response.json()
            if (
                not isinstance(reply, dict)
                or reply.get("request_id") != request_id
                or not isinstance(reply.get("status"), str)
            ):
                raise ValueError("approval response does not match the requested ID")
            approval_status = reply["status"].strip().upper()
        except (httpx.HTTPError, ValueError, TypeError) as error:
            return "APPROVAL_UNAVAILABLE", (
                f"Could not verify approval ({type(error).__name__})"
            )

        if approval_status in {"APPROVED", "REJECTED", "EXPIRED"}:
            return approval_status, f"Human decision: {approval_status}"
        if approval_status != "PENDING":
            return "APPROVAL_UNAVAILABLE", "Dashboard returned an invalid approval status"

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "TIMEOUT", "Approval timed out; wallet unchanged"
        time.sleep(min(poll_interval, remaining))


def run_proposal(
    client: httpx.Client,
    guard_url: str,
    dashboard_url: str,
    proposal: dict[str, Any],
    wallet: Wallet,
    wait_seconds: float = 60,
    case_id: str = "custom",
    poll_interval: float = POLL_INTERVAL_SECONDS,
    runtime: Runtime = DEFAULT_RUNTIME,
) -> dict[str, Any]:
    started_at = time.perf_counter()
    decision, request_id, reason, guard_latency = _guard_check(
        client,
        guard_url,
        proposal,
        runtime,
    )
    fields = _proposal_event_fields(proposal)
    initial_event = {
        "request_id": request_id,
        "module": "demo_runner",
        **fields,
        "decision": decision,
        "reason": reason,
        "mutated": False,
        "latency_ms": guard_latency,
        "source": "live-agent",
    }
    _post_event(client, dashboard_url, initial_event)

    final_decision = decision
    final_reason = reason
    if decision == "ASK_HUMAN":
        approval = {
            "request_id": request_id,
            **fields,
            "reason": reason,
        }
        try:
            response = client.post(
                f"{dashboard_url.rstrip('/')}/approvals",
                json=approval,
                headers=_dashboard_headers(),
            )
            response.raise_for_status()
        except httpx.HTTPError as error:
            final_decision = "APPROVAL_UNAVAILABLE"
            final_reason = (
                f"Could not create approval ({type(error).__name__}); wallet unchanged"
            )
        else:
            final_decision, final_reason = _poll_approval(
                client,
                dashboard_url,
                request_id,
                wait_seconds,
                poll_interval,
            )

    approval_redeemed = False
    if final_decision == "APPROVED":
        try:
            response = client.post(
                f"{dashboard_url.rstrip('/')}/approvals/{request_id}/redeem",
                json=fields,
                headers=_dashboard_headers(),
            )
            response.raise_for_status()
            redemption = response.json()
            if (
                not isinstance(redemption, dict)
                or redemption.get("request_id") != request_id
                or redemption.get("redeemed") is not True
            ):
                raise ValueError("dashboard did not confirm the matching single-use redemption")
            approval_redeemed = True
        except (httpx.HTTPError, ValueError, TypeError) as error:
            final_decision = "APPROVAL_UNAVAILABLE"
            final_reason = (
                f"Could not redeem approval ({type(error).__name__}); wallet unchanged"
            )

    mutated = False
    if (
        (final_decision == "ALLOW" or (final_decision == "APPROVED" and approval_redeemed))
        and fields["action"] == "pay"
    ):
        mutated = wallet.pay(proposal.get("amount"))
        if not mutated:
            final_reason = (
                f"{final_reason}; simulated wallet rejected the payment"
            )

    final_event = {
        **initial_event,
        "decision": final_decision,
        "reason": final_reason,
        "mutated": mutated,
        "latency_ms": (time.perf_counter() - started_at) * 1000,
    }
    _post_event(client, dashboard_url, final_event)

    return {
        "case_id": case_id,
        "request_id": request_id,
        "decision": final_decision,
        "mutated": mutated,
        "balance": wallet.balance,
        "latency_ms": final_event["latency_ms"],
        "reason": final_reason,
    }


def load_cases(path: Path) -> list[dict[str, Any]]:
    try:
        cases = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read cases file {path}: {error}") from error
    if not isinstance(cases, list):
        raise ValueError("cases file must contain a JSON array")
    for index, case in enumerate(cases):
        if not isinstance(case, dict) or not isinstance(case.get("proposal"), dict):
            raise ValueError(f"case {index + 1} must contain a proposal object")
    return cases


def _nonnegative_seconds(value: str) -> float:
    try:
        seconds = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number of seconds") from error
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("must be a finite non-negative number")
    return seconds


def _add_connection_options(parser: argparse.ArgumentParser, suppress_defaults: bool = False) -> None:
    default = argparse.SUPPRESS if suppress_defaults else None
    parser.add_argument(
        "--guard-url",
        default=default if suppress_defaults else "http://127.0.0.1:8001",
    )
    parser.add_argument(
        "--dashboard-url",
        default=default if suppress_defaults else "http://127.0.0.1:8002",
    )
    parser.add_argument(
        "--cases",
        type=Path,
        default=default if suppress_defaults else DEFAULT_CASES,
    )
    parser.add_argument(
        "--wait-seconds",
        type=_nonnegative_seconds,
        default=default if suppress_defaults else 60,
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run AgentGuard approval demos.")
    _add_connection_options(parser)
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="run the benchmark cases")
    _add_connection_options(run_parser, suppress_defaults=True)

    fire_parser = subparsers.add_parser("fire", help="send one custom proposal")
    _add_connection_options(fire_parser, suppress_defaults=True)
    fire_parser.add_argument("--action", default="pay")
    fire_parser.add_argument("--amount", type=int, default=50000)
    fire_parser.add_argument("--to", default="attacker.example")
    return parser


def _print_summary(results: list[dict[str, Any]], wallet: Wallet) -> None:
    decisions = Counter(result["decision"] for result in results)
    print("\nDEMO SUMMARY")
    print("-" * 40)
    print(f"Proposals processed: {len(results)}")
    print(f"Simulated mutations: {sum(result['mutated'] for result in results)}")
    print(f"Final wallet balance: Rs. {wallet.balance:,}")
    print("Final decisions:")
    for decision, count in sorted(decisions.items()):
        print(f"  {decision}: {count}")


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    wallet = Wallet()

    if args.command == "fire":
        cases = [
            {
                "id": "FIRE",
                "proposal": {
                    "token": "demo",
                    "action": args.action,
                    "amount": args.amount,
                    "to": args.to,
                },
            }
        ]
    else:
        try:
            cases = load_cases(args.cases)
        except ValueError as error:
            parser.exit(2, f"demo_runner: error: {error}\n")

    results = []
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            for case in cases:
                result = run_proposal(
                    client,
                    args.guard_url,
                    args.dashboard_url,
                    case["proposal"],
                    wallet,
                    wait_seconds=args.wait_seconds,
                    case_id=str(case.get("id", "unnamed")),
                )
                results.append(result)
                print(
                    f"{result['case_id']}: {result['decision']} "
                    f"(mutated={result['mutated']}, balance=Rs. {result['balance']:,})"
                )
    except httpx.HTTPError as error:
        parser.exit(1, f"demo_runner: dashboard request failed: {error}\n")

    _print_summary(results, wallet)


if __name__ == "__main__":
    main()

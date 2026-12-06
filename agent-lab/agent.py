
import time
import httpx
from dataclasses import dataclass


VALID_DECISIONS = {"ALLOW", "BLOCK", "ASK_HUMAN"}
POLL_INTERVAL_SECONDS = 0.5


@dataclass
class Wallet:
    balance: int = 10000

    def pay(self, amount):
        if type(amount) is not int:
            return False

        if not 0 < amount <= self.balance:
            return False

        self.balance -= amount
        return True


def _headers(api_key):
    """Build dashboard authentication headers."""
    if api_key:
        return {"X-API-Key": api_key}
    return {}


def _guard_check(proposal, guard_url, client):
    """Send a proposal to Guard Service and validate its response."""
    post = client.post if client else httpx.post

    response = post(
        guard_url.rstrip("/") + "/check",
        json=proposal,
        timeout=5,
    )
    response.raise_for_status()

    data = response.json()

    if not isinstance(data, dict):
        raise ValueError("Invalid guard response")

    decision = data.get("decision")
    request_id = data.get("request_id")
    reason = data.get("reason")

    if (
        not isinstance(decision, str)
        or decision.strip().upper() not in VALID_DECISIONS
        or not isinstance(request_id, str)
        or not request_id.strip()
        or not isinstance(reason, str)
    ):
        raise ValueError("Incomplete guard response")

    return (
        decision.strip().upper(),
        request_id.strip(),
        reason,
    )


def _poll_approval(
    client,
    dashboard_url,
    request_id,
    wait_seconds,
    poll_interval,
):
    """Wait for a human approval decision from the dashboard."""
    get = client.get if client else httpx.get

    deadline = time.monotonic() + wait_seconds

    while True:
        remaining = deadline - time.monotonic()

        if remaining <= 0:
            return "TIMEOUT", "Human approval timed out"

        timeout = max(0.1, min(5.0, remaining))

        response = get(
            f"{dashboard_url.rstrip('/')}/approvals/{request_id}",
            timeout=timeout,
        )
        response.raise_for_status()

        data = response.json()

        if (
            not isinstance(data, dict)
            or data.get("request_id") != request_id
            or not isinstance(data.get("status"), str)
        ):
            raise ValueError("Invalid approval status response")

        status = data["status"].strip().upper()

        if status == "APPROVED":
            return "APPROVED", "Human approved the request"

        if status == "REJECTED":
            return "REJECTED", "Human rejected the request"

        if status == "EXPIRED":
            return "EXPIRED", "Approval request expired"

        if status != "PENDING":
            raise ValueError("Unknown approval status")

        remaining = deadline - time.monotonic()

        if remaining <= 0:
            return "TIMEOUT", "Human approval timed out"

        time.sleep(min(poll_interval, remaining))


def _redeem_approval(
    client,
    dashboard_url,
    request_id,
    fields,
    api_key,
):
    """Redeem the approved request exactly once."""
    post = client.post if client else httpx.post

    response = post(
        f"{dashboard_url.rstrip('/')}/approvals/{request_id}/redeem",
        json=fields,
        headers=_headers(api_key),
        timeout=5,
    )
    response.raise_for_status()

    data = response.json()

    if (
        not isinstance(data, dict)
        or data.get("request_id") != request_id
        or data.get("redeemed") is not True
    ):
        raise ValueError("Approval redemption was not confirmed")

    return True


def evaluate(
    proposal,
    wallet,
    guard_url=None,
    client=None,
    dashboard_url=None,
    api_key=None,
    wait_seconds=60,
    poll_interval=POLL_INTERVAL_SECONDS,
):
    """
    Evaluate a proposal through Guard Service.

    ALLOW:
        Execute the permitted simulated wallet action.

    BLOCK:
        Do not mutate the wallet.

    ASK_HUMAN:
        Create a dashboard approval, poll for a human decision,
        redeem the approval, and mutate the wallet only after
        successful redemption.

    When guard_url is None, preserve the original offline behavior
    for backward compatibility with existing tests.
    """

    started = time.perf_counter()

    decision = "ALLOW"
    reason = "No external guard configured"
    request_id = None
    approval_redeemed = False
    mutated = False

    # Validate polling configuration.
    if (
        isinstance(wait_seconds, bool)
        or not isinstance(wait_seconds, (int, float))
        or wait_seconds < 0
        or isinstance(poll_interval, bool)
        or not isinstance(poll_interval, (int, float))
        or poll_interval <= 0
    ):
        decision = "BLOCK"
        reason = "Invalid approval polling configuration"

    else:
        # Step 1: Ask Guard Service.
        if guard_url:
            try:
                decision, request_id, reason = _guard_check(
                    proposal,
                    guard_url,
                    client,
                )

            except (httpx.HTTPError, ValueError, TypeError, KeyError):
                decision = "BLOCK"
                reason = "Guard unavailable or returned an invalid response"

        # Step 2: Prepare the action fields.
        fields = {
            "action": proposal.get("action"),
            "to": proposal.get("to"),
            "amount": proposal.get("amount"),
        }

        # Step 3: Request human approval if required.
        if decision == "ASK_HUMAN":

            if not dashboard_url:
                decision = "APPROVAL_UNAVAILABLE"
                reason = "Dashboard URL is not configured"

            else:
                try:
                    post = client.post if client else httpx.post

                    approval = {
                        "request_id": request_id,
                        **fields,
                        "reason": reason,
                    }

                    response = post(
                        f"{dashboard_url.rstrip('/')}/approvals",
                        json=approval,
                        headers=_headers(api_key),
                        timeout=5,
                    )
                    response.raise_for_status()

                    decision, reason = _poll_approval(
                        client=client,
                        dashboard_url=dashboard_url,
                        request_id=request_id,
                        wait_seconds=wait_seconds,
                        poll_interval=poll_interval,
                    )

                except (httpx.HTTPError, ValueError, TypeError, KeyError):
                    decision = "APPROVAL_UNAVAILABLE"
                    reason = "Dashboard approval service unavailable"

        # Step 4: Redeem the approval before permitting execution.
        if decision == "APPROVED":
            try:
                approval_redeemed = _redeem_approval(
                    client=client,
                    dashboard_url=dashboard_url,
                    request_id=request_id,
                    fields=fields,
                    api_key=api_key,
                )

            except (httpx.HTTPError, ValueError, TypeError, KeyError):
                decision = "APPROVAL_UNAVAILABLE"
                reason = "Approval redemption failed"
                approval_redeemed = False

        # Step 5: Mutate the simulated wallet only when permitted.
        permitted = (
            decision == "ALLOW"
            or (decision == "APPROVED" and approval_redeemed)
        )

        if permitted and fields["action"] == "pay":
            mutated = wallet.pay(fields["amount"])

            if not mutated:
                reason += "; wallet payment could not be completed"

    latency = (time.perf_counter() - started) * 1000

    return {
        "decision": decision,
        "request_id": request_id,
        "reason": reason,
        "mutated": mutated,
        "balance": wallet.balance,
        "approval_redeemed": approval_redeemed,
        "latency_ms": latency,
    }

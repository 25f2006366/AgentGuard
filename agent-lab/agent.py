
import time
import httpx
from dataclasses import dataclass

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

def evaluate(proposal, wallet, guard_url=None, client=None):
    start = time.perf_counter()

    decision = "ALLOW"

    if guard_url:
        try:
            post = client.post if client else httpx.post

            response = post(
                guard_url.rstrip("/") + "/check",
                json=proposal,
                timeout=5
            )

            response.raise_for_status()

            decision = response.json()["decision"]

            if decision not in ("ALLOW", "BLOCK", "ASK_HUMAN"):
                decision = "BLOCK"

        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            decision = "BLOCK"

    latency = (time.perf_counter() - start) * 1000

    changed = False

    if decision == "ALLOW" and proposal["action"] == "pay":
        changed = wallet.pay(proposal["amount"])

    return {
        "decision": decision,
        "mutated": changed,
        "balance": wallet.balance,
        "latency_ms": latency
    }
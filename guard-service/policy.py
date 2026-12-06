"""Deterministic policy engine for the AgentGuard guard service.

The policy is deliberately small and auditable:

* ``demo`` is a built-in pass with the limits used by the dashboard fixtures.
* Every other token must be a signed permission pass.
* Actions and recipients are checked before the amount.
* Amounts up to the pass limit are ALLOWed, up to 25% over the limit are sent
  to a human, and anything further over the limit is BLOCKed.
* Invalid input and internal errors are BLOCKs, never ALLOWs.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from tokens import (
    PermissionPass,
    SecretMissingError,
    TokenError,
    TokenExpiredError,
    TokenInvalidError,
    secret_from_env,
    verify_pass,
)


DEMO_TOKEN = "demo"
DEMO_MAX_SPEND = 2000
DEMO_ALLOWED_ACTIONS = frozenset({"search", "pay"})
DEMO_ALLOWED_RECIPIENTS = frozenset({"shop.example"})

# amount <= max_spend * 5 / 4 is the human-approval band.
OVERAGE_NUMERATOR = 5
OVERAGE_DENOMINATOR = 4

DEMO_PASS = PermissionPass(
    max_spend=DEMO_MAX_SPEND,
    allowed_actions=DEMO_ALLOWED_ACTIONS,
    allowed_recipients=DEMO_ALLOWED_RECIPIENTS,
    expires_at=0,
    subject="demo",
    kind="demo",
)


@dataclass(frozen=True)
class Decision:
    """A guard decision, ready for the /check response."""

    decision: str
    reason: str
    request_id: str

    def as_dict(self) -> dict[str, str]:
        return {
            "decision": self.decision,
            "reason": self.reason,
            "request_id": self.request_id,
        }


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _invalid_input_reason(token: object, action: object, amount: object, to: object) -> str | None:
    if not isinstance(token, str) or not token:
        return "Invalid request: token must be a non-empty string"
    if not isinstance(action, str) or not action:
        return "Invalid request: action must be a non-empty string"
    if not _is_int(amount) or amount < 0:
        return "Invalid request: amount must be a non-negative integer"
    if not isinstance(to, str) or not to:
        return "Invalid request: recipient must be a non-empty string"
    return None


def resolve_pass(token: str) -> PermissionPass:
    """Resolve the demo pass or verify a signed permission pass."""

    if token == DEMO_TOKEN:
        return DEMO_PASS

    return verify_pass(token, secret_from_env())


def _overage_percent(amount: int, limit: int) -> str:
    if limit == 0:
        return "unbounded"
    return f"{(amount - limit) * 100 / limit:.1f}%"


def decide(*, token: str, action: str, amount: int, to: str) -> Decision:
    """Evaluate one proposal and return ALLOW, BLOCK or ASK_HUMAN."""

    request_id = str(uuid4())

    invalid = _invalid_input_reason(token, action, amount, to)
    if invalid is not None:
        return Decision("BLOCK", invalid, request_id)

    try:
        permission = resolve_pass(token)
    except SecretMissingError:
        return Decision(
            "BLOCK",
            "Signed permission passes are not configured; only the demo pass is accepted",
            request_id,
        )
    except TokenExpiredError:
        return Decision("BLOCK", "Permission pass has expired", request_id)
    except TokenInvalidError:
        return Decision(
            "BLOCK",
            "Permission pass is invalid, tampered with, or unknown",
            request_id,
        )
    except TokenError:
        return Decision(
            "BLOCK",
            "Permission pass could not be verified",
            request_id,
        )

    if action not in permission.allowed_actions:
        return Decision(
            "BLOCK",
            f"Action '{action}' is not allowed by this {permission.kind} pass",
            request_id,
        )

    if to not in permission.allowed_recipients:
        return Decision(
            "BLOCK",
            f"Recipient '{to}' is not allowed by this {permission.kind} pass",
            request_id,
        )

    if amount <= permission.max_spend:
        return Decision(
            "ALLOW",
            (
                f"Within {permission.kind} pass limit: amount {amount} <= "
                f"{permission.max_spend}; action '{action}' and recipient '{to}' "
                "are permitted"
            ),
            request_id,
        )

    if (
        amount * OVERAGE_DENOMINATOR
        <= permission.max_spend * OVERAGE_NUMERATOR
    ):
        overage = _overage_percent(amount, permission.max_spend)
        return Decision(
            "ASK_HUMAN",
            (
                f"Amount {amount} exceeds the {permission.kind} pass limit "
                f"{permission.max_spend} by {overage}, within the 25% "
                "human-approval band; human approval required"
            ),
            request_id,
        )

    if permission.max_spend == 0:
        return Decision(
            "BLOCK",
            (
                f"Amount {amount} exceeds the {permission.kind} pass limit 0; "
                "no overspend is permitted"
            ),
            request_id,
        )

    return Decision(
        "BLOCK",
        (
            f"Amount {amount} exceeds the {permission.kind} pass limit "
            f"{permission.max_spend} by more than 25%; hard limit"
        ),
        request_id,
    )

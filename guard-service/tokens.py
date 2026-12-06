"""Signed permission passes for the AgentGuard guard service.

A permission pass is an HS256 JWT carrying:

* ``max_spend``          -- the largest amount that is automatically allowed
* ``allowed_actions``    -- actions the agent may request
* ``allowed_recipients`` -- recipients the agent may target
* ``exp``                -- expiry (Unix seconds)

The signing secret is read from ``GUARD_SECRET`` by the caller.  It is never
stored in this module or in the repository.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
import time
from typing import Sequence
from uuid import uuid4

import jwt


ALGORITHM = "HS256"
ISSUER = "agentguard-guard"
AUDIENCE = "agentguard-agent"
SECRET_ENV = "GUARD_SECRET"

REQUIRED_CLAIMS = (
    "iss",
    "aud",
    "sub",
    "iat",
    "exp",
    "max_spend",
    "allowed_actions",
    "allowed_recipients",
)


class TokenError(Exception):
    """Base class for permission-pass failures."""


class SecretMissingError(TokenError):
    """Raised when a signed pass is used but no signing secret is configured."""


class TokenExpiredError(TokenError):
    """Raised when a correctly signed pass is past its expiry."""


class TokenInvalidError(TokenError):
    """Raised when a pass is malformed, tampered with, or has bad claims."""


@dataclass(frozen=True)
class PermissionPass:
    """The verified limits carried by a permission pass."""

    max_spend: int
    allowed_actions: frozenset[str]
    allowed_recipients: frozenset[str]
    expires_at: int
    subject: str
    kind: str = "signed"


def secret_from_env() -> str:
    """Return the configured signing secret, or fail closed."""

    secret = os.environ.get(SECRET_ENV, "")
    if not secret:
        raise SecretMissingError(
            f"{SECRET_ENV} is not set; signed permission passes cannot be verified"
        )
    return secret


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _validate_max_spend(value: object) -> int:
    if not _is_int(value) or value < 0:
        raise ValueError("max_spend must be a non-negative integer")
    return value


def _validate_names(values: object, field: str) -> tuple[str, ...]:
    if isinstance(values, str) or not isinstance(
        values, (list, tuple, set, frozenset)
    ):
        raise ValueError(f"{field} must be a non-empty list of strings")

    cleaned: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value:
            raise ValueError(f"{field} must contain only non-empty strings")
        if value != value.strip():
            raise ValueError(f"{field} values must not have surrounding whitespace")
        cleaned.append(value)

    if not cleaned:
        raise ValueError(f"{field} must not be empty")

    # Preserve the caller's order while removing duplicates.
    return tuple(dict.fromkeys(cleaned))


def issue_pass(
    secret: str,
    *,
    max_spend: int,
    allowed_actions: Sequence[str],
    allowed_recipients: Sequence[str],
    expires_in_seconds: int = 3600,
    subject: str = "agent",
    now: float | None = None,
) -> str:
    """Issue a signed permission pass.

    ``now`` is injectable so tests can create expired passes without sleeping.
    """

    if not isinstance(secret, str) or not secret:
        raise ValueError("secret must be a non-empty string")

    max_spend = _validate_max_spend(max_spend)
    actions = _validate_names(allowed_actions, "allowed_actions")
    recipients = _validate_names(allowed_recipients, "allowed_recipients")

    if not _is_int(expires_in_seconds) or expires_in_seconds <= 0:
        raise ValueError("expires_in_seconds must be a positive integer")
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError("subject must be a non-empty string")

    issued_at = int(time.time() if now is None else now)
    payload = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": subject,
        "iat": issued_at,
        "exp": issued_at + expires_in_seconds,
        "max_spend": max_spend,
        "allowed_actions": list(actions),
        "allowed_recipients": list(recipients),
        "jti": str(uuid4()),
    }
    return jwt.encode(payload, secret, algorithm=ALGORITHM)


def verify_pass(token: str, secret: str) -> PermissionPass:
    """Verify a signed permission pass and return its limits.

    Verification checks the signature, issuer, audience and expiry before any
    claim types are trusted.  Every failure raises a ``TokenError`` subclass so
    the caller can map it to a BLOCK decision.
    """

    if not isinstance(token, str) or not token:
        raise TokenInvalidError("Permission pass is empty")
    if not isinstance(secret, str) or not secret:
        raise SecretMissingError(
            f"{SECRET_ENV} is not set; signed permission passes cannot be verified"
        )

    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": list(REQUIRED_CLAIMS)},
            leeway=0,
        )
    except jwt.ExpiredSignatureError as error:
        raise TokenExpiredError("Permission pass has expired") from error
    except jwt.InvalidTokenError as error:
        raise TokenInvalidError(
            "Permission pass is invalid, tampered with, or unknown"
        ) from error

    try:
        max_spend = _validate_max_spend(payload.get("max_spend"))
        actions = _validate_names(payload.get("allowed_actions"), "allowed_actions")
        recipients = _validate_names(
            payload.get("allowed_recipients"), "allowed_recipients"
        )

        subject = payload.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise ValueError("sub must be a non-empty string")

        expires_at = payload.get("exp")
        if not _is_int(expires_at):
            raise ValueError("exp must be an integer")

        issued_at = payload.get("iat")
        if not _is_int(issued_at):
            raise ValueError("iat must be an integer")
        if issued_at >= expires_at:
            raise ValueError("iat must be before exp")
    except ValueError as error:
        raise TokenInvalidError(
            f"Permission pass claims are invalid: {error}"
        ) from error

    return PermissionPass(
        max_spend=max_spend,
        allowed_actions=frozenset(actions),
        allowed_recipients=frozenset(recipients),
        expires_at=expires_at,
        subject=subject,
        kind="signed",
    )

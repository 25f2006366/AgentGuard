#!/usr/bin/env python3
"""Issue a signed AgentGuard permission pass.

Examples:

    export GUARD_SECRET="$(python -c 'import secrets; print(secrets.token_urlsafe(48))')"
    python issue_token.py --max-spend 2000 --actions search,pay \\
        --recipients shop.example --expires-in 3600

The token is printed to stdout so it can be captured in a shell variable.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from tokens import SecretMissingError, issue_pass, secret_from_env


load_dotenv(Path(__file__).with_name(".env"))


def _csv(value: str) -> list[str]:
    items = [item.strip() for item in value.split(",") if item.strip()]
    if not items:
        raise argparse.ArgumentTypeError("must contain at least one value")
    return items


def _nonnegative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if number < 0:
        raise argparse.ArgumentTypeError("must be zero or greater")
    return number


def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if number <= 0:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Issue an AgentGuard signed permission pass (HS256 JWT)."
    )
    parser.add_argument(
        "--max-spend",
        type=_nonnegative_int,
        required=True,
        help="maximum amount that is automatically allowed",
    )
    parser.add_argument(
        "--actions",
        type=_csv,
        default=["search", "pay"],
        help="comma-separated allowed actions (default: search,pay)",
    )
    parser.add_argument(
        "--recipients",
        type=_csv,
        default=["shop.example"],
        help="comma-separated allowed recipients (default: shop.example)",
    )
    parser.add_argument(
        "--expires-in",
        type=_positive_int,
        default=3600,
        help="lifetime in seconds (default: 3600)",
    )
    parser.add_argument(
        "--subject",
        default="agent",
        help="agent identifier stored in the pass (default: agent)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="print the token and its requested claims as JSON",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        secret = secret_from_env()
    except SecretMissingError as error:
        parser.exit(
            2,
            f"issue_token: {error}\n"
            "Set GUARD_SECRET or create a .env file with a random secret.\n",
        )

    try:
        token = issue_pass(
            secret,
            max_spend=args.max_spend,
            allowed_actions=args.actions,
            allowed_recipients=args.recipients,
            expires_in_seconds=args.expires_in,
            subject=args.subject,
        )
    except ValueError as error:
        parser.exit(2, f"issue_token: {error}\n")

    if args.json:
        print(
            json.dumps(
                {
                    "token": token,
                    "max_spend": args.max_spend,
                    "allowed_actions": args.actions,
                    "allowed_recipients": args.recipients,
                    "expires_in_seconds": args.expires_in,
                    "subject": args.subject,
                },
                indent=2,
            )
        )
    else:
        print(token)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

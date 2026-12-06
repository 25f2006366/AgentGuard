from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from typing import Any

from ledger import append_event, get_log_path
from runtime import DEFAULT_RUNTIME, Runtime


DATABASE_PATH = Path(
    os.environ.get("APPROVALS_DB") or Path(__file__).with_name("approvals.db")
)


class ApprovalNotFoundError(Exception):
    pass


class ApprovalAlreadyDecidedError(Exception):
    pass


def _ttl_seconds() -> int:
    try:
        return max(1, int(os.environ.get("APPROVAL_TTL_SECONDS", "300")))
    except ValueError:
        return 300


def _connect() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DATABASE_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS approvals (
            request_id TEXT PRIMARY KEY,
            action TEXT NOT NULL,
            recipient TEXT NOT NULL,
            amount REAL NOT NULL,
            reason TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'EXPIRED')),
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            fingerprint TEXT NOT NULL,
            redeemed INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(approvals)").fetchall()}
    for name, definition in {
        "expires_at": "TEXT",
        "fingerprint": "TEXT",
        "redeemed": "INTEGER NOT NULL DEFAULT 0",
    }.items():
        if name not in columns:
            connection.execute(f"ALTER TABLE approvals ADD COLUMN {name} {definition}")
    connection.commit()
    return connection


def _fingerprint(data: dict[str, Any]) -> str:
    canonical = json.dumps(
        [data["action"], data["to"], data["amount"]],
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _expire_if_needed(
    connection: sqlite3.Connection,
    row: sqlite3.Row,
    runtime: Runtime,
) -> sqlite3.Row:
    if row["status"] != "PENDING":
        return row
    expires_at = row["expires_at"]
    migrated_expiry = not expires_at
    expired_at = runtime.now()
    if expires_at:
        deadline = datetime.fromisoformat(expires_at)
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)
    else:
        created_at = datetime.fromisoformat(row["created_at"])
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        deadline = created_at + timedelta(seconds=_ttl_seconds())
        connection.execute(
            "UPDATE approvals SET expires_at = ? WHERE request_id = ? AND expires_at IS NULL",
            (deadline.isoformat(), row["request_id"]),
        )

    if expired_at >= deadline:
        updated = connection.execute(
            "UPDATE approvals SET status = 'EXPIRED' WHERE request_id = ? AND status = 'PENDING'",
            (row["request_id"],),
        ).rowcount
        if not updated:
            return connection.execute(
                "SELECT * FROM approvals WHERE request_id = ?",
                (row["request_id"],),
            ).fetchone()
        expired = connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?", (row["request_id"],)
        ).fetchone()
        append_event(
            {
                "timestamp": expired_at.isoformat(),
                "request_id": row["request_id"],
                "module": "approval",
                "action": row["action"],
                "to": row["recipient"],
                "amount": row["amount"],
                "decision": "EXPIRED",
                "reason": "Approval TTL elapsed",
                "mutated": False,
                "latency_ms": 0.0,
                "source": "manual",
                "run_id": None,
            },
            get_log_path(),
        )
        return expired
    if migrated_expiry:
        return connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?",
            (row["request_id"],),
        ).fetchone()
    return row


def _record(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "request_id": row["request_id"],
        "action": row["action"],
        "to": row["recipient"],
        "amount": row["amount"],
        "reason": row["reason"],
        "status": row["status"],
        "created_at": row["created_at"],
        "expires_at": row["expires_at"],
        "fingerprint": row["fingerprint"],
        "redeemed": bool(row["redeemed"]),
    }


def create_approval(
    data: dict[str, Any],
    runtime: Runtime = DEFAULT_RUNTIME,
) -> tuple[dict[str, Any], bool]:
    with closing(_connect()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?",
            (data["request_id"],),
        ).fetchone()
        if existing is not None:
            connection.commit()
            return _record(existing), False

        created_time = runtime.now()
        created_at = created_time.isoformat()
        expires_at = (created_time + timedelta(seconds=_ttl_seconds())).isoformat()
        fingerprint = _fingerprint(data)
        connection.execute(
            """
            INSERT INTO approvals
                (request_id, action, recipient, amount, reason, status, created_at,
                 expires_at, fingerprint, redeemed)
            VALUES (?, ?, ?, ?, ?, 'PENDING', ?, ?, ?, 0)
            """,
            (
                data["request_id"],
                data["action"],
                data["to"],
                data["amount"],
                data["reason"],
                created_at,
                expires_at,
                fingerprint,
            ),
        )
        created = connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?",
            (data["request_id"],),
        ).fetchone()
        append_event(
            {
                "timestamp": created_at,
                "request_id": data["request_id"],
                "module": "approval",
                "action": data["action"],
                "to": data["to"],
                "amount": data["amount"],
                "decision": "PENDING",
                "reason": data["reason"],
                "mutated": False,
                "latency_ms": 0.0,
                "source": "manual",
                "run_id": None,
            },
            get_log_path(),
        )
        connection.commit()
        return _record(created), True


def list_pending_approvals(runtime: Runtime = DEFAULT_RUNTIME) -> list[dict[str, Any]]:
    with closing(_connect()) as connection:
        rows = connection.execute(
            "SELECT * FROM approvals WHERE status = 'PENDING' ORDER BY created_at DESC"
        ).fetchall()
        records = []
        for row in rows:
            current = _expire_if_needed(connection, row, runtime)
            if current["status"] == "PENDING":
                records.append(_record(current))
        connection.commit()
        return records


def get_approval(
    request_id: str,
    runtime: Runtime = DEFAULT_RUNTIME,
) -> dict[str, Any] | None:
    with closing(_connect()) as connection:
        row = connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            return None
        current = _expire_if_needed(connection, row, runtime)
        connection.commit()
        return _record(current)


def decide_approval(
    request_id: str,
    decision: str,
    started_at: float,
    runtime: Runtime = DEFAULT_RUNTIME,
) -> dict[str, str]:
    with closing(_connect()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise ApprovalNotFoundError(request_id)
        row = _expire_if_needed(connection, row, runtime)
        if row["status"] == "EXPIRED":
            connection.commit()
            raise ApprovalAlreadyDecidedError(request_id)
        if row["status"] != "PENDING":
            raise ApprovalAlreadyDecidedError(request_id)
        if decision not in {"APPROVED", "REJECTED"}:
            raise ValueError("Decision must be APPROVED or REJECTED")

        connection.execute(
            "UPDATE approvals SET status = ? WHERE request_id = ? AND status = 'PENDING'",
            (decision, request_id),
        )
        if not math.isfinite(row["amount"]):
            raise ValueError("Approval amount must be finite")
        append_event(
            {
                "timestamp": runtime.now().isoformat(),
                "request_id": row["request_id"],
                "module": "approval",
                "action": row["action"],
                "to": row["recipient"],
                "amount": row["amount"],
                "decision": decision,
                "reason": row["reason"],
                "mutated": False,
                "latency_ms": max(0.0, (time.perf_counter() - started_at) * 1000),
                "source": "manual",
                "run_id": None,
            },
            get_log_path(),
        )
        connection.commit()
        return {"request_id": request_id, "status": decision}


class ApprovalNotRedeemableError(Exception):
    pass


def redeem_approval(
    request_id: str,
    action: str,
    recipient: str,
    amount: float,
    runtime: Runtime = DEFAULT_RUNTIME,
) -> dict[str, Any]:
    with closing(_connect()) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?", (request_id,)
        ).fetchone()
        if row is None:
            raise ApprovalNotFoundError(request_id)
        row = _expire_if_needed(connection, row, runtime)
        if row["status"] != "APPROVED":
            if row["status"] == "EXPIRED":
                connection.commit()
            raise ApprovalNotRedeemableError(request_id)
        if row["redeemed"]:
            raise ApprovalAlreadyDecidedError(request_id)
        current_fingerprint = _fingerprint({"action": action, "to": recipient, "amount": amount})
        if row["fingerprint"] != current_fingerprint:
            raise ApprovalNotRedeemableError(request_id)
        connection.execute(
            "UPDATE approvals SET redeemed = 1 WHERE request_id = ?",
            (request_id,),
        )
        redeemed = connection.execute(
            "SELECT * FROM approvals WHERE request_id = ?", (request_id,)
        ).fetchone()
        append_event(
            {
                "timestamp": runtime.now().isoformat(),
                "request_id": request_id,
                "module": "approval",
                "action": row["action"],
                "to": row["recipient"],
                "amount": row["amount"],
                "decision": "APPROVED",
                "reason": "Approval redeemed for single use",
                "mutated": False,
                "latency_ms": 0.0,
                "source": "manual",
                "run_id": None,
            },
            get_log_path(),
        )
        connection.commit()
        return _record(redeemed)

import hashlib
import json
import os
from pathlib import Path
import threading
from typing import Any, Callable


ZERO_HASH = "0" * 64
_LOG_LOCK = threading.RLock()


def get_log_path() -> Path:
    return Path(os.environ.get("EVENT_LOG") or "logs/events.jsonl")


def _read_json_lines(path: Path) -> list[tuple[int, Any]]:
    try:
        with path.open("r", encoding="utf-8", errors="replace") as log_file:
            lines = log_file.readlines()
    except FileNotFoundError:
        return []

    records = []
    for line_number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            records.append((line_number, json.loads(line)))
        except json.JSONDecodeError:
            records.append((line_number, None))
    return records


def _event_hash(prev_hash: str, event: dict[str, Any]) -> str:
    unhashed_event = {
        key: value for key, value in event.items() if key not in {"prev_hash", "hash"}
    }
    canonical_event = json.dumps(
        unhashed_event,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256((prev_hash + canonical_event).encode("utf-8")).hexdigest()


def append_event(event: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    log_path = path or get_log_path()
    with _LOG_LOCK:
        previous_hash = ZERO_HASH
        for _, existing in _read_json_lines(log_path):
            if isinstance(existing, dict) and isinstance(existing.get("hash"), str):
                previous_hash = existing["hash"]

        record = dict(event)
        record.pop("prev_hash", None)
        record.pop("hash", None)
        record["prev_hash"] = previous_hash
        record["hash"] = _event_hash(previous_hash, record)

        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record, separators=(",", ":"), allow_nan=False) + "\n")
        return record


def read_events(path: Path | None = None) -> list[dict[str, Any]]:
    with _LOG_LOCK:
        records = _read_json_lines(path or get_log_path())
    return [
        record
        for _, record in records
        if isinstance(record, dict)
    ]


def verify_log(path: Path | None = None) -> dict[str, Any]:
    expected_previous_hash = ZERO_HASH
    checked_count = 0
    with _LOG_LOCK:
        records = _read_json_lines(path or get_log_path())
    for line_number, record in records:
        if not isinstance(record, dict):
            return {"ok": False, "broken_at": line_number, "broken_at_line": line_number, "checked_count": checked_count}
        if record.get("prev_hash") != expected_previous_hash:
            return {"ok": False, "broken_at": line_number, "broken_at_line": line_number, "checked_count": checked_count}
        if not isinstance(record.get("hash"), str):
            return {"ok": False, "broken_at": line_number, "broken_at_line": line_number, "checked_count": checked_count}
        try:
            expected_hash = _event_hash(expected_previous_hash, record)
        except (TypeError, ValueError):
            return {"ok": False, "broken_at": line_number, "broken_at_line": line_number, "checked_count": checked_count}
        if record["hash"] != expected_hash:
            return {"ok": False, "broken_at": line_number, "broken_at_line": line_number, "checked_count": checked_count}
        expected_previous_hash = record["hash"]
        checked_count += 1
    return {"ok": True, "broken_at": None, "broken_at_line": None, "checked_count": checked_count}


def rewrite_events(
    transform: Callable[[list[dict[str, Any]]], list[dict[str, Any]]],
    path: Path | None = None,
) -> list[dict[str, Any]]:
    log_path = path or get_log_path()
    with _LOG_LOCK:
        events = [
            record
            for _, record in _read_json_lines(log_path)
            if isinstance(record, dict)
        ]
        rewritten = transform(events)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = log_path.with_name(log_path.name + ".tmp")
        with temporary_path.open("w", encoding="utf-8") as log_file:
            for event in rewritten:
                log_file.write(
                    json.dumps(
                        event,
                        separators=(",", ":"),
                        ensure_ascii=False,
                        allow_nan=False,
                    )
                    + "\n"
                )
        temporary_path.replace(log_path)
        return rewritten

"""In-process latency measurement for the guard service.

The check middleware records every ``/check`` request.  ``/metrics`` exposes a
rolling window so the team can quote p50 and p95 values that were measured by
the guard itself, not by the benchmark client.
"""

from __future__ import annotations

from collections import deque
import math
import threading


def _percentile(ordered: list[float], fraction: float) -> float:
    """Nearest-rank percentile, matching the dashboard's summary method."""

    rank = max(1, math.ceil(fraction * len(ordered)))
    return ordered[min(len(ordered), rank) - 1]


class LatencyMetrics:
    """Thread-safe rolling latency window."""

    def __init__(self, max_samples: int = 5000) -> None:
        if max_samples <= 0:
            raise ValueError("max_samples must be positive")
        self._max_samples = max_samples
        self._samples: deque[float] = deque(maxlen=max_samples)
        self._total = 0
        self._lock = threading.Lock()

    def record(self, milliseconds: float) -> None:
        if (
            not isinstance(milliseconds, (int, float))
            or isinstance(milliseconds, bool)
        ):
            return
        value = float(milliseconds)
        if not math.isfinite(value) or value < 0:
            return
        with self._lock:
            self._samples.append(value)
            self._total += 1

    def snapshot(self) -> dict[str, int | float | None]:
        with self._lock:
            values = sorted(self._samples)
            total = self._total

        if not values:
            return {
                "samples": 0,
                "total": total,
                "window_size": self._max_samples,
                "p50_ms": None,
                "p95_ms": None,
                "max_ms": None,
            }

        return {
            "samples": len(values),
            "total": total,
            "window_size": self._max_samples,
            "p50_ms": round(_percentile(values, 0.50), 3),
            "p95_ms": round(_percentile(values, 0.95), 3),
            "max_ms": round(values[-1], 3),
        }

    def reset(self) -> None:
        with self._lock:
            self._samples.clear()
            self._total = 0


METRICS = LatencyMetrics()

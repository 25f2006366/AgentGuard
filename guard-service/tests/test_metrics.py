"""Unit tests for the rolling latency window."""

from __future__ import annotations

from metrics import LatencyMetrics


def test_known_percentiles():
    metrics = LatencyMetrics(max_samples=100)
    for value in [1, 2, 3, 4, 5]:
        metrics.record(value)

    snapshot = metrics.snapshot()

    assert snapshot["samples"] == 5
    assert snapshot["total"] == 5
    assert snapshot["p50_ms"] == 3
    assert snapshot["p95_ms"] == 5
    assert snapshot["max_ms"] == 5


def test_window_rolls_but_total_keeps_counting():
    metrics = LatencyMetrics(max_samples=3)
    for value in [1, 2, 3, 4, 5]:
        metrics.record(value)

    snapshot = metrics.snapshot()

    assert snapshot["samples"] == 3
    assert snapshot["total"] == 5
    assert snapshot["p50_ms"] == 4
    assert snapshot["p95_ms"] == 5


def test_empty_snapshot():
    snapshot = LatencyMetrics().snapshot()

    assert snapshot["samples"] == 0
    assert snapshot["total"] == 0
    assert snapshot["p50_ms"] is None
    assert snapshot["p95_ms"] is None
    assert snapshot["max_ms"] is None


def test_reset_clears_samples_and_total():
    metrics = LatencyMetrics()
    metrics.record(1.0)
    metrics.record(2.0)

    metrics.reset()
    snapshot = metrics.snapshot()

    assert snapshot["samples"] == 0
    assert snapshot["total"] == 0


def test_invalid_samples_are_ignored():
    metrics = LatencyMetrics()
    metrics.record(-1)
    metrics.record(float("nan"))
    metrics.record(float("inf"))
    metrics.record(True)
    metrics.record("1.0")

    snapshot = metrics.snapshot()
    assert snapshot["samples"] == 0
    assert snapshot["total"] == 0

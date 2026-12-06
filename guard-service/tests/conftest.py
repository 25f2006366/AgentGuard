"""Shared pytest fixtures for the guard service."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import app as app_module
from metrics import METRICS


TEST_SECRET = "unit-test-only-secret-" + "a" * 48


@pytest.fixture(autouse=True)
def guard_environment(monkeypatch: pytest.MonkeyPatch):
    """Give every test a known signing secret and clean latency window."""

    monkeypatch.setenv("GUARD_SECRET", TEST_SECRET)
    METRICS.reset()
    yield
    METRICS.reset()


@pytest.fixture
def client():
    with TestClient(app_module.app) as test_client:
        yield test_client

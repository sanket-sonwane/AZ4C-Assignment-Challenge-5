"""Test defaults: deterministic rules-only mode unless a test opts in."""
from __future__ import annotations

import pytest

from support import llm_reader


@pytest.fixture(autouse=True)
def _deterministic_defaults(monkeypatch):
    monkeypatch.setenv("AGENT_USE_LLM", "0")
    llm_reader.reset_breaker()

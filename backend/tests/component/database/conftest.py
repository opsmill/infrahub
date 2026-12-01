from __future__ import annotations

import pytest

from infrahub.database import load_signal_registry
from infrahub.database.load_signal import ReferenceQueryLoadTracker


@pytest.fixture
def stress_tracker(monkeypatch: pytest.MonkeyPatch) -> ReferenceQueryLoadTracker:
    # A clock that never advances keeps every sample inside the window.
    tracker = ReferenceQueryLoadTracker(observers=[], clock=lambda: 0.0)
    monkeypatch.setattr(load_signal_registry, "_reference_query_load_tracker", tracker)
    return tracker

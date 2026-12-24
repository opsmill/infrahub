from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub import config

if TYPE_CHECKING:
    from collections.abc import Generator

RETRY_LIMIT = 3


@pytest.fixture
def database_retries_without_wait() -> Generator[None]:
    """Run a write that fails with a transient database error up to `RETRY_LIMIT` times, without waiting."""
    settings = config.SETTINGS.database
    original = (settings.retry_limit, settings.retry_base_delay, settings.retry_max_delay, settings.retry_jitter_max)
    settings.retry_limit = RETRY_LIMIT
    settings.retry_base_delay = 0.0
    settings.retry_max_delay = 0.0
    settings.retry_jitter_max = 0.0
    yield
    settings.retry_limit, settings.retry_base_delay, settings.retry_max_delay, settings.retry_jitter_max = original

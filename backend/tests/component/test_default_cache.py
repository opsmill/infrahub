import pytest
from fast_depends import Provider

from infrahub import config
from infrahub.workers.dependencies import build_cache, get_cache
from tests.adapters.cache import ClaimAwareCache, MemoryCache


class TestWithoutRedis:
    async def test_the_cache_is_in_memory(self) -> None:
        cache = await get_cache()

        assert isinstance(cache, ClaimAwareCache)
        assert await get_cache() is cache

    async def test_a_cache_set_in_the_configuration_is_used(self, monkeypatch: pytest.MonkeyPatch) -> None:
        cache = MemoryCache()
        monkeypatch.setattr(config.OVERRIDE, "cache", cache)

        assert await get_cache() is cache

    async def test_a_requested_memory_cache_is_used(self, memory_cache: MemoryCache) -> None:
        assert await get_cache() is memory_cache


class TestWithRedis:
    @pytest.fixture
    def redis(self) -> None:
        """Stand in for the fixture that starts Redis, which this test does not need."""

    @pytest.mark.usefixtures("redis")
    def test_the_cache_is_not_replaced(self, dependency_provider: Provider) -> None:
        assert build_cache not in dependency_provider.overrides

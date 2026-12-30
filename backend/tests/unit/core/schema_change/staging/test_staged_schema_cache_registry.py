from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache
from infrahub.core.schema_change.staging.staged_schema_cache_registry import get_staged_schema_cache


def test_the_cache_of_the_process_is_the_same_on_each_call() -> None:
    cache = get_staged_schema_cache()

    assert isinstance(cache, StagedSchemaCache)
    assert get_staged_schema_cache() is cache

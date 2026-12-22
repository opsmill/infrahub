from __future__ import annotations

from functools import cache

from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache


@cache
def get_staged_schema_cache() -> StagedSchemaCache:
    """Return the staged schema cache of this process, built on the first call."""
    return StagedSchemaCache()

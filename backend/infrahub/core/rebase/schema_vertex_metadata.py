from __future__ import annotations

from typing import override

from infrahub.core.merge.schema_step_applier import SchemaVertexMetadataStore


class NoSchemaVertexMetadataStore(SchemaVertexMetadataStore):
    """Copies nothing, for a rebase, whose schema saves stamp no vertex that existed before them."""

    @override
    async def copy_previous_metadata(self) -> None:
        return None

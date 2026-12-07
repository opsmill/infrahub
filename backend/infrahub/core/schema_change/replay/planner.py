from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.schema_change.enums import SchemaChangeSource
    from infrahub.core.schema_change.operations import SchemaOperation


@dataclass(frozen=True)
class StoredSchemaChange:
    """An applied schema change of one branch, with its operations in their stored order."""

    schema_change_id: str
    version: int
    summary: str
    source: SchemaChangeSource
    operations: tuple[SchemaOperation, ...]

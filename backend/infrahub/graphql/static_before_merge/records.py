"""Schema change records held in memory, served in place of stored records."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema_change.failing_node_filter import FailingNodesOfViewer
    from infrahub.core.schema_change.models import (
        SchemaChange,
        SchemaChangeMigration,
        SchemaChangeStep,
        SchemaChangeValidationSummary,
    )


@dataclass(frozen=True)
class StaticSchemaChangeRecords:
    """The records of an impact and of an application, keyed as the loaders of a request look them up."""

    steps: Mapping[str, Sequence[SchemaChangeStep]] = field(default_factory=dict)
    """By the ID of an impact or of an application, in the order of position."""

    schema_changes: Mapping[str, SchemaChange] = field(default_factory=dict)
    """By step ID."""

    target_versions: Mapping[str, int] = field(default_factory=dict)
    """By step ID."""

    migrations: Mapping[str, Sequence[SchemaChangeMigration]] = field(default_factory=dict)
    """By step ID, in the order of position."""

    validations: Mapping[str, Sequence[SchemaChangeValidationSummary]] = field(default_factory=dict)
    """By step ID, or by application ID for the validations of the final check of a merge."""

    failing_nodes: Mapping[str, FailingNodesOfViewer] = field(default_factory=dict)
    """By validation ID."""

    migration_causes: Mapping[str, tuple[SchemaItemCause, ...]] = field(default_factory=dict)
    """By migration ID."""

    validation_causes: Mapping[str, tuple[SchemaItemCause, ...]] = field(default_factory=dict)
    """By validation ID."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.graph import GRAPH_VERSION

if TYPE_CHECKING:
    from infrahub.core.registry import Registry
    from infrahub.core.schema.schema_branch import SchemaBranch


class RegistrySchemaBranches:
    """Read from the registry the schema of the default branch and of every migrated branch that owns its schema."""

    def __init__(self, registry: Registry) -> None:
        self._registry = registry

    def altered_names(self) -> list[str]:
        """Return the names of the branches that own their schema and whose data is migrated to the current graph."""
        # A branch waiting for its upgrade rebase stores a schema that the current code cannot load incrementally.
        return [
            name
            for name in self._registry.get_altered_schema_branches()
            if self._registry.branch[name].graph_version == GRAPH_VERSION
        ]

    def in_scope(self) -> dict[str, SchemaBranch]:
        """Return the schema branches by branch name, the default branch first."""
        return {
            name: self._registry.schema.get_schema_branch(name=name)
            for name in [self._registry.default_branch, *self.altered_names()]
        }

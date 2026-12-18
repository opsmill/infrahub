from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.registry import Registry
    from infrahub.core.schema.schema_branch import SchemaBranch


class RegistrySchemaBranches:
    """Read from the registry the schema of the default branch and of every branch that owns its schema."""

    def __init__(self, registry: Registry) -> None:
        self._registry = registry

    def in_scope(self) -> dict[str, SchemaBranch]:
        """Return the schema branches by branch name, the default branch first."""
        return {
            name: self._registry.schema.get_schema_branch(name=name)
            for name in [self._registry.default_branch, *self._registry.get_altered_schema_branches()]
        }

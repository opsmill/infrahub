from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.tasks.registry import refresh_branches

if TYPE_CHECKING:
    from infrahub.core.registry import Registry
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import StoredSchemaReader
    from infrahub.database import InfrahubDatabase

    from .branches import RegistrySchemaBranches


class StoredSchemaLoader:
    """Bring the schema of the default branch and of every branch that owns its schema up to the stored schema.

    A process that loaded only the default branch's schema, or loaded it before another process stored a newer one,
    would otherwise work from that older or missing schema.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        registry: Registry,
        schema_reader: StoredSchemaReader,
        schema_branches: RegistrySchemaBranches,
    ) -> None:
        self._db = db
        self._registry = registry
        self._schema_reader = schema_reader
        self._schema_branches = schema_branches

    async def load(self) -> dict[str, SchemaBranch]:
        """Return the stored schema of the default branch, then of each branch that owns its schema, by branch name."""
        await refresh_branches(db=self._db)
        for name in self._registry.get_altered_schema_branches():
            await self._load_if_outdated(name=name)
        return self._schema_branches.in_scope()

    async def _load_if_outdated(self, name: str) -> None:
        """Replace the schema the registry holds for the branch when its hash differs from the stored one."""
        branch = self._registry.branch[name]
        if self._registry.schema.get_schema_branch(name=name).get_hash() == branch.active_schema_hash.main:
            return
        self._registry.schema.set_schema_branch(name=name, schema=await self._schema_reader.load_schema(branch=branch))

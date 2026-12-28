from __future__ import annotations

from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from types import TracebackType

    from infrahub.core.models import SchemaBranchHash
    from infrahub.core.schema.manager import SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch


class RegistrySchemaKeeper:
    """Keeps the registry schema of a branch, with the hash of the branch, for the length of a `with` block.

    The steps of a rebase replace the registry schema of the branch and leave its hash, and a refresh of the branches
    loads a schema only when the hash differs. The keeper lets the caller put the schema back without the database. It
    drops the schema when the block ends, because the traceback of an error that left the block keeps the keeper alive.
    """

    def __init__(
        self, *, schema_manager: SchemaManager, branch_name: str, schema_hash: SchemaBranchHash | None
    ) -> None:
        self.schema_manager = schema_manager
        self.branch_name = branch_name
        self.schema_hash = schema_hash
        self._schema: SchemaBranch | None = None

    def __enter__(self) -> Self:
        if self.schema_manager.has_schema_branch(name=self.branch_name):
            # A refresh of the registry deletes from its shared cache the node schemas that no current branch uses.
            schema = self.schema_manager.get_schema_branch(name=self.branch_name).duplicate_with_own_cache(
                name=self.branch_name
            )
            schema.purge_unused_cache_entries()
            self._schema = schema
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._schema = None

    def put_back(self) -> None:
        """Set the kept schema in the registry, for a caller that holds the local schema lock.

        Nothing is set when the registry held no schema for the branch at the start of the block.
        """
        if self._schema is not None:
            self.schema_manager.set_schema_branch(name=self.branch_name, schema=self._schema)

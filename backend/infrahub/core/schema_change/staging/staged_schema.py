from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaEntry
from infrahub.exceptions import StagedSchemaChangeInvalidError, StagedSchemaChangeNotFoundError

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import (
        BranchSchemaCopyReader,
        BranchStateReader,
        StagedOperationFitChecker,
        StagedSchemaChangeReader,
        StagedSchemaVersionReader,
    )
    from infrahub.core.schema_change.repository import StagedSchemaVersion
    from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache


class StagedSchemaProvider:
    """Returns the schema that the staged schema change of a branch would produce, from the cache of this process when it is current."""

    def __init__(
        self,
        *,
        versions: StagedSchemaVersionReader,
        schema_changes: StagedSchemaChangeReader,
        branch_reader: BranchStateReader,
        schema_reader: BranchSchemaCopyReader,
        operation_checker: StagedOperationFitChecker,
        cache: StagedSchemaCache,
        default_branch_name: str,
    ) -> None:
        """Build the provider.

        Args:
            operation_checker: Checks the operations and returns the schema they produce, processed as saving it
                would leave it, without the kinds that the operations remove.

        """
        self.versions = versions
        self.schema_changes = schema_changes
        self.branch_reader = branch_reader
        self.schema_reader = schema_reader
        self.operation_checker = operation_checker
        self.cache = cache
        self.default_branch_name = default_branch_name

    async def get(self, *, branch: Branch) -> SchemaBranch:
        """Return the schema of the branch with its staged schema change applied; the schema of the branch is unchanged.

        The cached schema is returned when it was built from the schema hashes of the branch and of the default branch
        and from the staged schema change that the database holds now. Otherwise the schema is built again from the
        stored schema of the branch and becomes the branch's one cache entry.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            StagedSchemaChangeNotFoundError: When the branch holds no staged schema change.
            StagedSchemaChangeInvalidError: When an operation no longer fits the schema of the branch, or the
                operations produce a schema that is not valid.

        """
        version = await self.versions.get_staged_schema_version(
            branch=branch.name, default_branch=self.default_branch_name
        )
        if version.schema_change_id is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)
        cached = self.cache.get(branch=branch.name)
        if cached is not None and _is_built_from(entry=cached, version=version):
            return cached.schema

        entry = await self._build(branch=branch)
        self.cache.store(branch=branch.name, entry=entry)
        return entry.schema

    async def _build(self, branch: Branch) -> StagedSchemaEntry:
        staged = await self.schema_changes.get_staged_schema_change(branch=branch.name)
        if staged is None:
            raise StagedSchemaChangeNotFoundError(branch_name=branch.name)
        default_branch = (
            branch
            if branch.name == self.default_branch_name
            else await self.branch_reader.get_branch(name=self.default_branch_name)
        )
        # The registry changes its schemas in place and purges from its node cache every node that no branch uses.
        state = await self.schema_reader.read_copy(branch=branch)
        default_branch_state = (
            state if default_branch is branch else await self.schema_reader.read_copy(branch=default_branch)
        )

        check = self.operation_checker.check(
            branch_schema=state.schema, default_branch_schema=default_branch_state.schema, operations=staged.operations
        )
        if check.schema is None:
            raise StagedSchemaChangeInvalidError(
                branch_name=branch.name, invalid_operations=check.problems, schema_error=check.schema_error
            )
        check.schema.purge_unused_cache_entries()
        return StagedSchemaEntry(
            schema_hash=state.schema_hash,
            default_branch_schema_hash=default_branch_state.schema_hash,
            schema_change_id=str(staged.schema_change.uuid),
            schema=check.schema,
        )


def _is_built_from(entry: StagedSchemaEntry, version: StagedSchemaVersion) -> bool:
    return (
        entry.schema_hash == version.schema_hash
        and entry.default_branch_schema_hash == version.default_branch_schema_hash
        and entry.schema_change_id == version.schema_change_id
    )

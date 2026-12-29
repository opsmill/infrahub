from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaEntry, StagedSchemaRefusal
from infrahub.exceptions import (
    STAGED_SCHEMA_VIEW_NOT_FOUND_NEXT_STEP,
    BranchNotFoundError,
    StagedSchemaChangeInvalidError,
    StagedSchemaChangeNotFoundError,
)

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.protocols import (
        BranchSchemaOwnCacheReader,
        StagedOperationFitChecker,
        StagedSchemaVersionReader,
    )
    from infrahub.core.schema_change.repository import StagedSchemaVersion
    from infrahub.core.schema_change.staging.apply_gate import StagedApplyGate
    from infrahub.core.schema_change.staging.staged_schema_cache import StagedSchemaCache


class StagedSchemaProvider:
    """Returns the schema that the staged schema change of a branch would produce, from the cache of this process when it is current."""

    def __init__(
        self,
        *,
        versions: StagedSchemaVersionReader,
        gate: StagedApplyGate,
        schema_reader: BranchSchemaOwnCacheReader,
        operation_checker: StagedOperationFitChecker,
        cache: StagedSchemaCache,
        default_branch_name: str,
    ) -> None:
        """Build the provider.

        Args:
            gate: Returns the staged schema change, and refuses it while an apply of it runs or after one stopped,
                because the apply saves the schema of the branch before it ends the staged schema change.
            operation_checker: Checks the operations and returns the schema they produce, processed as saving it
                would leave it, without the kinds that the operations remove.

        """
        self.versions = versions
        self.gate = gate
        self.schema_reader = schema_reader
        self.operation_checker = operation_checker
        self.cache = cache
        self.default_branch_name = default_branch_name

    async def get(self, *, branch: Branch) -> SchemaBranch:
        """Return the schema of the branch with its staged schema change applied; the schema of the branch is unchanged.

        The cached schema, or the cached refusal of its operations, is returned when it was built from the schema hashes
        of the branch and of the default branch and from the staged schema change that the database holds now.
        Otherwise the schema is built again from the stored schema of the branch, and the schema or the refusal becomes
        the branch's one cache entry. A read that finds no branch, or no staged schema change, drops the branch's entry.

        When the operations do not fit, the staged schema change is read again, because an apply, a discard or a
        staging during the build can make them not fit: an apply that started gives
        `StagedSchemaChangeApplyUnfinishedError` and stores nothing, a change that is no longer staged gives
        `StagedSchemaChangeNotFoundError`, and one that a staging replaced is built once more.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            StagedSchemaChangeNotFoundError: When the branch holds no staged schema change.
            StagedSchemaChangeApplyUnfinishedError: When the schema is built again while an apply of the staged
                schema change runs, or after one stopped with its worker; an entry that still matches is returned.
            StagedSchemaChangeInvalidError: When an operation no longer fits the schema of the branch, or the
                operations produce a schema that is not valid.

        """
        version = await self._read_version(branch_name=branch.name)
        cached = self.cache.get(branch=branch.name)
        if cached is not None and _is_built_from(entry=cached, version=version):
            return _schema_of(entry=cached, branch_name=branch.name)

        built = await self._build(branch_name=branch.name)
        if isinstance(built, StagedSchemaRefusal):
            await self.gate.refuse_unfinished_apply(branch_name=branch.name)
            current = await self._read_version(branch_name=branch.name)
            if current.schema_change_id != built.schema_change_id:
                built = await self._build(branch_name=branch.name)
        self.cache.store(branch=branch.name, entry=built)
        return _schema_of(entry=built, branch_name=branch.name)

    async def _read_version(self, branch_name: str) -> StagedSchemaVersion:
        try:
            version = await self.versions.get_staged_schema_version(
                branch=branch_name, default_branch=self.default_branch_name
            )
        except BranchNotFoundError:
            self.cache.clear(branch=branch_name)
            raise
        if version.schema_change_id is None:
            self.cache.clear(branch=branch_name)
            raise StagedSchemaChangeNotFoundError(
                branch_name=branch_name, next_step=STAGED_SCHEMA_VIEW_NOT_FOUND_NEXT_STEP
            )
        return version

    async def _build(self, branch_name: str) -> StagedSchemaEntry | StagedSchemaRefusal:
        staged = await self.gate.refuse_unfinished_apply(branch_name=branch_name)
        if staged is None:
            self.cache.clear(branch=branch_name)
            raise StagedSchemaChangeNotFoundError(
                branch_name=branch_name, next_step=STAGED_SCHEMA_VIEW_NOT_FOUND_NEXT_STEP
            )
        try:
            state = await self.schema_reader.read_with_own_cache(branch_name=branch_name)
        except BranchNotFoundError:
            self.cache.clear(branch=branch_name)
            raise
        default_branch_state = (
            state
            if branch_name == self.default_branch_name
            else await self.schema_reader.read_with_own_cache(branch_name=self.default_branch_name)
        )

        check = self.operation_checker.check(
            branch_schema=state.schema, default_branch_schema=default_branch_state.schema, operations=staged.operations
        )
        schema_change_id = str(staged.schema_change.uuid)
        if check.schema is None:
            return StagedSchemaRefusal(
                schema_hash=state.schema_hash,
                default_branch_schema_hash=default_branch_state.schema_hash,
                schema_change_id=schema_change_id,
                invalid_operations=check.problems,
                schema_error=check.schema_error,
            )
        check.schema.purge_unused_cache_entries()
        return StagedSchemaEntry(
            schema_hash=state.schema_hash,
            default_branch_schema_hash=default_branch_state.schema_hash,
            schema_change_id=schema_change_id,
            schema=check.schema,
        )


def _schema_of(entry: StagedSchemaEntry | StagedSchemaRefusal, branch_name: str) -> SchemaBranch:
    if isinstance(entry, StagedSchemaRefusal):
        raise StagedSchemaChangeInvalidError(
            branch_name=branch_name, invalid_operations=entry.invalid_operations, schema_error=entry.schema_error
        )
    return entry.schema


def _is_built_from(entry: StagedSchemaEntry | StagedSchemaRefusal, version: StagedSchemaVersion) -> bool:
    return (
        entry.schema_hash == version.schema_hash
        and entry.default_branch_schema_hash == version.default_branch_schema_hash
        and entry.schema_change_id == version.schema_change_id
    )

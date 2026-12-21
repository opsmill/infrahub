from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.schema_change.staging.stager import StagingCandidate
from infrahub.core.schema_change.submitted_candidate import build_candidate_from_submitted_schemas
from infrahub.exceptions import BranchStatusError, ValidationError

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.branch.status_checker import BranchStatusChecker
    from infrahub.core.schema import SchemaRoot
    from infrahub.core.schema.cleared_fields import SchemaFieldClears
    from infrahub.core.schema_change.candidate import SchemaCandidateBuilder
    from infrahub.core.schema_change.protocols import BranchRegistrySchemaReader
    from infrahub.database import InfrahubDatabase


class StoredBranchStagingCandidateReader:
    """Reads a branch as stored, refuses it when it does not accept writes, and builds the candidate of schema files."""

    def __init__(
        self,
        *,
        db: InfrahubDatabase,
        candidate_builder: SchemaCandidateBuilder,
        schema_reader: BranchRegistrySchemaReader,
        branch_status_checker: BranchStatusChecker,
        default_branch_name: str,
    ) -> None:
        self.db = db
        self.candidate_builder = candidate_builder
        self.schema_reader = schema_reader
        self.branch_status_checker = branch_status_checker
        self.default_branch_name = default_branch_name

    async def read_branch(self, *, branch_name: str) -> Branch:
        """Read the branch as stored, once it accepts writes.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            ValidationError: When the branch does not accept writes.

        """
        branch = await Branch.get_by_name(db=self.db, name=branch_name)
        try:
            await self.branch_status_checker.check(branch=branch)
        except BranchStatusError as err:
            raise ValidationError(input_value=str(err)) from err
        return branch

    async def build_candidate(
        self,
        *,
        branch: Branch,
        schemas: Sequence[SchemaRoot],
        clears: SchemaFieldClears,
        file_clears: Sequence[SchemaFieldClears],
    ) -> StagingCandidate:
        """Build the candidate of the schema files over the stored schema of the branch.

        `clears` is what the files state together and `file_clears` what each file states, in the order of `schemas`.

        The registry of this worker is reloaded first when it holds an older schema of the branch or of the default
        branch. The caller holds the global schema lock, which holds the schema lock of this worker, so no reload
        changes those schemas while the candidate is built.

        Raises:
            BranchNotFoundError: When the database does not hold the branch.
            SchemaNotValidError: When a `migrate` block refuses the files, or they are not a valid update of the schema
                of the branch.
            SchemaNotFoundError: When a file gives a kind of the branch schema an ID that the branch schema does not
                hold.
            SchemaOperationsRebuildError: When the operations built from the files cannot be applied, or when the
                schema they build differs from the files laid over the branch schema.

        """
        submitted = await build_candidate_from_submitted_schemas(
            db=self.db,
            candidate_builder=self.candidate_builder,
            branch_schema=await self.schema_reader.refresh_registry(branch_name=branch.name),
            default_branch_schema=await self.schema_reader.refresh_registry(branch_name=self.default_branch_name),
            schemas=schemas,
            clears=clears,
            file_clears=file_clears,
        )
        return StagingCandidate(
            branch=branch,
            candidate=submitted.candidate,
            warnings=[*submitted.id_warnings, *submitted.rename_warnings, *submitted.candidate.warnings],
        )

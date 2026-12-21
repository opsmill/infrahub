from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.diff.model.path import BranchTrackingId
from infrahub.core.models import SchemaUpdateValidationResult
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators import CONSTRAINT_VALIDATOR_MAP
from infrahub.exceptions import DatabaseError, QueryTimeoutError, SchemaNotFoundError, ValidationError
from infrahub.log import get_logger

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.diff.repository.repository import DiffRepository
    from infrahub.core.merge.cleared_value_resolver import ClearedValueResolver
    from infrahub.core.models import SchemaUpdateConstraintInfo, SchemaUpdateMigrationInfo
    from infrahub.core.schema.manager import SchemaDiff, SchemaManager
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

log = get_logger()


class MergeSchemaAnalyzer:
    """Compare the source and destination branch schemas to derive merge/rebase migrations and validations."""

    def __init__(
        self,
        db: InfrahubDatabase,
        source_branch: Branch,
        destination_branch: Branch,
        diff_repository: DiffRepository,
        schema_manager: SchemaManager,
        cleared_value_resolver: ClearedValueResolver,
    ) -> None:
        self.db = db
        self.source_branch = source_branch
        self.destination_branch = destination_branch
        self.diff_repository = diff_repository
        self.schema_manager = schema_manager
        self.cleared_value_resolver = cleared_value_resolver

        self._source_schema: SchemaBranch | None = None
        self._destination_schema: SchemaBranch | None = None
        self._common_ancestor_schema: SchemaBranch | None = None

    @property
    def source_schema(self) -> SchemaBranch:
        if not self._source_schema:
            self._source_schema = self.schema_manager.get_schema_branch(name=self.source_branch.name).duplicate()

        return self._source_schema

    @property
    def destination_schema(self) -> SchemaBranch:
        if not self._destination_schema:
            self._destination_schema = self.schema_manager.get_schema_branch(
                name=self.destination_branch.name
            ).duplicate()

        return self._destination_schema

    @property
    def common_ancestor_schema(self) -> SchemaBranch:
        if self._common_ancestor_schema:
            return self._common_ancestor_schema
        raise ValueError("_common_ancestor_schema hasn't been initialized")

    async def get_common_ancestor_schema(self) -> SchemaBranch:
        """Retrieve the schema of the source branch when the branch was created.

        Using the destination schema at ``branched_from`` ensures that changes on the destination
        branch that have been added to the source branch via rebases are properly reflected.

        For now we are querying the full schema, but this is something we'll need to revisit in the future by either:
         - having a faster way to pull a previous version of the schema
         - using the diff generated from the data.
        """
        if self._common_ancestor_schema:
            return self._common_ancestor_schema

        self._common_ancestor_schema = await self.schema_manager.load_schema_from_db(
            db=self.db,
            branch=self.destination_branch,
            at=Timestamp(self.source_branch.branched_from),
        )

        return self._common_ancestor_schema

    async def has_schema_changes(self) -> bool:
        diff_summary = await self.diff_repository.summary(
            base_branch_name=self.destination_branch.name,
            diff_branch_names=[self.source_branch.name],
            tracking_id=BranchTrackingId(name=self.source_branch.name),
            # SchemaGeneric omitted: a generic's migration-relevant changes surface on Attribute/Relationships and inheriting SchemaNodes
            filters={"kind": {"includes": ["SchemaNode", "SchemaAttribute", "SchemaRelationship"]}},
        )
        if not diff_summary:
            return False
        return bool(diff_summary.num_added or diff_summary.num_removed or diff_summary.num_updated)

    async def get_candidate_schema(self) -> SchemaBranch:
        """Return the destination schema updated with the source schema, with the values the source branch cleared.

        Raises:
            ValueError, ValidationError, SchemaNotFoundError, DatabaseError, QueryTimeoutError: When the schemas
                differ and the schema changes of the source branch cannot be read, or when the source branch changed
                its schema and the schema at the creation of the source branch cannot be loaded.

        """
        candidate_schema = self._get_overlaid_schema()
        # Only a branch that changed its schema can hold a cleared value; the hashes skip the diff query when equal.
        if self.source_schema.get_hash() == self.destination_schema.get_hash() or not await self.has_schema_changes():
            return candidate_schema

        common_ancestor_schema = await self.get_common_ancestor_schema()
        self.cleared_value_resolver.resolve(
            candidate=candidate_schema,
            source=self.source_schema,
            destination=self.destination_schema,
            common_ancestor=common_ancestor_schema,
        )
        return candidate_schema

    async def get_candidate_schema_for_check(self) -> SchemaBranch:
        """Return the candidate schema, keeping the destination's value of each cleared field when a read it needs fails.

        A check reports on the branch without changing it, so it continues without the cleared values instead of failing.
        """
        try:
            return await self.get_candidate_schema()
        except (ValueError, ValidationError, SchemaNotFoundError, DatabaseError, QueryTimeoutError):
            log.warning(
                f"Unable to read the schema changes of branch '{self.source_branch.name}' or the schema of "
                f"'{self.destination_branch.name}' at its creation, the candidate schema keeps the destination's value "
                "of each field the branch cleared",
                branch=self.source_branch.name,
                exc_info=True,
            )
            return self._get_overlaid_schema()

    def _get_overlaid_schema(self) -> SchemaBranch:
        # For now, we retrieve the latest schema for each branch from the registry
        # In the future it would be good to generate the object SchemaUpdateValidationResult from message.branch_diff
        candidate_schema = self.destination_schema.duplicate()
        candidate_schema.update(schema=self.source_schema.duplicate())
        return candidate_schema

    async def get_3ways_diff_schema(self) -> SchemaDiff:
        # To calculate the migrations that we need to execute we need
        # the initial version of the schema when the branch was created
        # and we need to calculate a 3 ways comparison between
        # - The initial schema and the current schema in the source branch
        # - The initial schema and the current schema in the destination branch
        common_ancestor_schema = await self.get_common_ancestor_schema()

        diff_source = common_ancestor_schema.diff(other=self.source_schema)
        diff_destination = common_ancestor_schema.diff(other=self.destination_schema)
        return diff_source + diff_destination

    async def calculate_migrations(self, target_schema: SchemaBranch) -> list[SchemaUpdateMigrationInfo]:
        diff_3way = await self.get_3ways_diff_schema()
        validation = SchemaUpdateValidationResult.init(diff=diff_3way, schema=target_schema)
        return validation.migrations

    async def calculate_validations(self, target_schema: SchemaBranch) -> list[SchemaUpdateConstraintInfo]:
        diff_3way = await self.get_3ways_diff_schema()
        validation = SchemaUpdateValidationResult.init(diff=diff_3way, schema=target_schema)
        return validation.constraints

    async def calculate_source_validations(self, target_schema: SchemaBranch) -> list[SchemaUpdateConstraintInfo]:
        """Return the constraints of the source branch's own schema changes, including those their migrations bring."""
        common_ancestor_schema = await self.get_common_ancestor_schema()
        validation = SchemaUpdateValidationResult.init(
            diff=common_ancestor_schema.diff(other=self.source_schema), schema=target_schema
        )
        validation.add_validator_for_migration(validator_map=CONSTRAINT_VALIDATOR_MAP)
        return validation.constraints

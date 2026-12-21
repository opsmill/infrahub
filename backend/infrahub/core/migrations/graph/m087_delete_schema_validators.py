from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub import config
from infrahub.core.branch.data_deleter import MAX_AGNOSTIC_PEER_BATCH_SIZE
from infrahub.core.constants import GLOBAL_BRANCH_NAME, RelationshipStatus
from infrahub.core.migrations.shared import ArbitraryMigration, MigrationResult
from infrahub.core.query import Query, QueryType

if TYPE_CHECKING:
    from infrahub.core.migrations.shared import MigrationInput
    from infrahub.database import InfrahubDatabase


SCHEMA_VALIDATOR_TARGETS = "MATCH (node:CoreSchemaValidator|CoreSchemaCheck|SchemaValidatorCheckPendingDeletion)"
# Closed and deleted edges also belong to the history of these branch-agnostic kinds.
SCHEMA_VALIDATORS_AND_CHECKS = (
    SCHEMA_VALIDATOR_TARGETS + "\nWHERE EXISTS { MATCH (node)-[:IS_PART_OF {branch: $global_branch}]->(:Root) }"
)


class MarkSchemaValidatorChecksQuery(Query):
    """Keep checks identifiable after a batch removes their validator links."""

    name = "mark-schema-validator-checks"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, batch_size: int) -> None:
        super().__init__()
        self.params.update(
            global_branch=GLOBAL_BRANCH_NAME, active=RelationshipStatus.ACTIVE.value, batch_size=batch_size
        )
        self.add_to_query("""
        MATCH (validator:CoreSchemaValidator)-[v:IS_RELATED]-(:Relationship {name: "validator__check"})
              -[c:IS_RELATED]-(check:CoreCheck)
        WHERE NOT check:CoreSchemaCheck
          AND EXISTS { MATCH (validator)-[:IS_PART_OF {branch: $global_branch}]->(:Root) }
          AND all(edge IN [v, c] WHERE edge.branch = $global_branch AND edge.status = $active AND edge.to IS NULL)
          AND NOT EXISTS {
              MATCH (check)-[a:IS_RELATED]-(:Relationship {name: "validator__check"})-[b:IS_RELATED]-(other:CoreValidator)
              WHERE NOT other:CoreSchemaValidator
                AND all(edge IN [a, b] WHERE edge.branch = $global_branch AND edge.status = $active AND edge.to IS NULL)
          }
        WITH DISTINCT check
        CALL (check) {
            SET check:SchemaValidatorCheckPendingDeletion
        } IN TRANSACTIONS OF $batch_size ROWS
        """)


class DeleteSchemaValidatorFieldsQuery(Query):
    name = "delete-schema-validator-fields"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, batch_size: int) -> None:
        super().__init__()
        self.params.update(global_branch=GLOBAL_BRANCH_NAME, batch_size=batch_size)
        self.add_to_query(SCHEMA_VALIDATORS_AND_CHECKS)
        self.add_to_query("""
        MATCH (node)-[:HAS_ATTRIBUTE|IS_RELATED {branch: $global_branch}]-(field:Attribute|Relationship)
        WITH DISTINCT field
        CALL (field) {
            DETACH DELETE field
        } IN TRANSACTIONS OF $batch_size ROWS
        """)


class DeleteSchemaValidatorsQuery(Query):
    name = "delete-schema-validators"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, batch_size: int) -> None:
        super().__init__()
        self.params.update(global_branch=GLOBAL_BRANCH_NAME, batch_size=batch_size)
        self.add_to_query(SCHEMA_VALIDATORS_AND_CHECKS)
        self.add_to_query("""
        CALL (node) {
            DETACH DELETE node
        } IN TRANSACTIONS OF $batch_size ROWS
        """)


class SchemaValidatorsQuery(Query):
    name = "schema-validators"
    type = QueryType.READ

    def __init__(self) -> None:
        super().__init__()
        self.add_to_query(SCHEMA_VALIDATOR_TARGETS)
        self.return_labels = ["node.uuid AS uuid"]


class Migration087(ArbitraryMigration):
    """Remove schema validators and their checks from every proposed change, including their history."""

    name: str = "087_delete_schema_validators"
    description: str = "Delete schema validators and checks from all proposed changes"
    minimum_version: int = 86

    async def execute(self, migration_input: MigrationInput) -> MigrationResult:
        batch_size = min(config.SETTINGS.database.query_size_limit, MAX_AGNOSTIC_PEER_BATCH_SIZE)
        # A validator can own many checks, so fields are deleted in batches and nodes stay reachable until then.
        try:
            await MarkSchemaValidatorChecksQuery(batch_size=batch_size).execute(db=migration_input.db)
            await DeleteSchemaValidatorFieldsQuery(batch_size=batch_size).execute(db=migration_input.db)
            await DeleteSchemaValidatorsQuery(batch_size=batch_size).execute(db=migration_input.db)
        # The upgrade must stop before updating the graph version if any pass fails.
        except Exception as exc:  # noqa: BLE001
            return MigrationResult(errors=[f"Unable to delete schema validators and checks: {exc}"])
        return MigrationResult()

    async def validate_migration(self, db: InfrahubDatabase) -> MigrationResult:
        remaining = await SchemaValidatorsQuery().count(db=db)
        if remaining:
            return MigrationResult(errors=[f"{remaining} schema validator or check nodes remain."])
        return MigrationResult()

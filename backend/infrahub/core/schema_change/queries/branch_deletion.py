from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.constants.database import DatabaseType
from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class SchemaChangeDeleteByBranchQuery(Query):
    """Delete the schema change records of a branch: what it loaded, its merges that were not applied, and its impacts.

    In this order, each in batches that commit on their own:

    1. the applications of the schema changes of the branch whose `target_branch` is the branch, which are its loads and the
       applies of its staged schema change: the migration and validation records of their steps, then each
       application with its steps;
    2. the applications whose `source_branch` is the branch and whose status is not applied: the records of their
       steps, the validation records that hang from them, their steps, then the applications;
    3. the records of the steps of each impact, its data validations, its steps, then the impact
    4. the operations of the schema changes of the branch, then the schema changes.

    An applied application whose `source_branch` is the branch is kept with its steps; a step of it that is linked to
    a schema change of the branch loses that edge. A deletion that stops part way leaves no record that the next run
    does not reach, and running it again deletes the rest. It needs an auto-commit transaction.
    """

    name = "schema-change-delete-by-branch"
    type = QueryType.WRITE
    insert_return = False
    insert_limit = False

    def __init__(self, branch_name: str, batch_size: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["batch_size"] = batch_size
        self.params["applied_application_status"] = SchemaChangeApplicationStatus.APPLIED.value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        # A load is deleted in the batch that deletes its steps, because no other record of the branch reaches it.
        query = (
            """
        MATCH (:%(schema_change_label)s {branch: $branch_name})-[:%(schema_change_has_step)s]->(:%(step_label)s)
            <-[:%(application_has_step)s]-(load:%(application_label)s {target_branch: $branch_name})
        WITH DISTINCT load
        MATCH (load)-[:%(application_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(load_record)
        CALL (load_record) {
            DETACH DELETE load_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_load_records
        MATCH (:%(schema_change_label)s {branch: $branch_name})-[:%(schema_change_has_step)s]->(:%(step_label)s)
            <-[:%(application_has_step)s]-(load:%(application_label)s {target_branch: $branch_name})
        WITH DISTINCT load
        CALL (load) {
            FOREACH (
                step IN [(load)-[:%(application_has_step)s]->(load_step:%(step_label)s) | load_step] |
                DETACH DELETE step
            )
            DETACH DELETE load
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_loads
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        MATCH (merge)-[:%(application_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(merge_record)
        CALL (merge_record) {
            DETACH DELETE merge_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merge_records
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        MATCH (merge)-[:%(application_has_validation)s]->(merge_validation:%(validation_label)s)
        CALL (merge_validation) {
            DETACH DELETE merge_validation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merge_validations
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        MATCH (merge)-[:%(application_has_step)s]->(merge_step:%(step_label)s)
        CALL (merge_step) {
            DETACH DELETE merge_step
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merge_steps
        MATCH (merge:%(application_label)s {source_branch: $branch_name})
        WHERE merge.status <> $applied_application_status
        CALL (merge) {
            DETACH DELETE merge
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_merges
        MATCH (:%(impact_label)s {branch: $branch_name})-[:%(impact_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(impact_record)
        CALL (impact_record) {
            DETACH DELETE impact_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_impact_records
        MATCH (:%(impact_label)s {branch: $branch_name})-[:%(impact_has_validation)s]->(impact_validation:%(validation_label)s)
        CALL (impact_validation) {
            DETACH DELETE impact_validation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_impact_validations
        MATCH (:%(impact_label)s {branch: $branch_name})-[:%(impact_has_step)s]->(impact_step:%(step_label)s)
        CALL (impact_step) {
            DETACH DELETE impact_step
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_impact_steps
        MATCH (impact:%(impact_label)s {branch: $branch_name})
        CALL (impact) {
            DETACH DELETE impact
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_impacts
        MATCH (:%(schema_change_label)s {branch: $branch_name})-[:%(has_operation)s]->(operation:%(operation_label)s)
        CALL (operation) {
            DETACH DELETE operation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_operations
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name})
        CALL (schema_change) {
            DETACH DELETE schema_change
        } IN TRANSACTIONS OF $batch_size ROWS
        RETURN count(*) AS nbr_deleted
        """
            % CYPHER_NAMES
        )
        if db.db_type is DatabaseType.MEMGRAPH:
            query = db.dialect.adapt_transactions(query, batch_size="$batch_size")
        self.add_to_query(query)
        self.return_labels = ["nbr_deleted"]

    def get_data(self) -> int:
        """Return the number of schema changes deleted."""
        result = self.get_result()
        if result is None:
            return 0
        return result.get_as_type(label="nbr_deleted", return_type=int)

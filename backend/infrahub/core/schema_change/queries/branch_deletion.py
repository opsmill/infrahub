from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus
from infrahub.core.schema_change.queries.owned import delete_owned_schema_changes

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


BRANCH_APPLICATIONS_SUBQUERY = (
    """CALL () {
            MATCH (application:%(application_label)s {target_branch: $branch_name})
            RETURN application
            UNION ALL
            MATCH (application:%(application_label)s {source_branch: $branch_name})
            WHERE application.status <> $applied_application_status
            RETURN application
        }"""
    % CYPHER_NAMES
)
"""Return each application that is deleted with the branch as `application`, through the index of each property."""


class SchemaChangeDeleteByBranchQuery(Query):
    """Delete the schema change records of a branch: its schema changes, its applications and its impacts.

    In this order, each in batches that commit on their own:

    1. the applications that wrote to the branch, which are its loads, the applies of its staged schema change and its
       rebases, and the merges of the branch that are not applied: the records of their steps, the validation records
       that hang from them, their steps, the schema changes that they own with their operations, then the applications;
    2. the records of the steps of each impact, its data validations, its steps, then the impact;
    3. the operations of the schema changes of the branch, then the schema changes.

    An applied merge of the branch is kept with its steps; a step of it that is linked to a schema change of the branch
    loses that edge. A deletion that stops part way leaves no record that the next run does not reach, and running it
    again deletes the rest. It needs an auto-commit transaction.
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
        query = """
        %(branch_applications)s
        MATCH (application)-[:%(application_has_step)s]->(:%(step_label)s)
            -[:%(step_has_migration)s|%(step_has_validation)s]->(step_record)
        CALL (step_record) {
            DETACH DELETE step_record
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_step_records
        %(branch_applications)s
        MATCH (application)-[:%(application_has_validation)s]->(application_validation:%(validation_label)s)
        CALL (application_validation) {
            DETACH DELETE application_validation
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_application_validations
        %(branch_applications)s
        MATCH (application)-[:%(application_has_step)s]->(application_step:%(step_label)s)
        CALL (application_step) {
            DETACH DELETE application_step
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_application_steps
        %(delete_owned_schema_changes)s
        %(branch_applications)s
        CALL (application) {
            DETACH DELETE application
        } IN TRANSACTIONS OF $batch_size ROWS
        WITH count(*) AS nbr_applications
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
        """ % {
            **CYPHER_NAMES,
            "branch_applications": BRANCH_APPLICATIONS_SUBQUERY,
            "delete_owned_schema_changes": delete_owned_schema_changes(match_applications=BRANCH_APPLICATIONS_SUBQUERY),
        }
        self.add_to_query(query)
        self.return_labels = ["nbr_deleted"]

    def get_data(self) -> int:
        """Return the number of schema changes of the branch deleted, without those that an application owned."""
        result = self.get_result()
        if result is None:
            return 0
        return result.get_as_type(label="nbr_deleted", return_type=int)

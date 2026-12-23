from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeStatus

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema_change.record_serializer import RecordProperties


class SchemaChangeOperationNamesUpdateQuery(Query):
    """Set the summary of applied schema changes of a branch, and the properties given of their operations by position.

    A schema change that is not stored, that belongs to another branch or that is not applied is left as it is.
    """

    name = "schema-change-operation-names-update"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, schema_changes: Sequence[Mapping[str, object]], **kwargs: Any) -> None:
        """Build the query.

        Args:
            schema_changes: Each schema change as its `schema_change_id`, its `summary`, and `operations`, a list of
                the `position` of an operation and the `properties` to set on it.

        """
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["schema_changes"] = [dict(schema_change) for schema_change in schema_changes]
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value
        # No index holds `position`, so each stored operation of a schema change is looked up in the list given.
        query = (
            """
        UNWIND $schema_changes AS moved
        MATCH (schema_change:%(schema_change_label)s {uuid: moved.schema_change_id})
        WHERE schema_change.branch = $branch_name AND schema_change.status = $applied_status
        SET schema_change.summary = moved.summary
        WITH schema_change, moved
        CALL (schema_change, moved) {
            MATCH (schema_change)-[:%(has_operation)s]->(stored_operation:%(operation_label)s)
            UNWIND [item IN moved.operations WHERE item.position = stored_operation.position] AS moved_operation
            SET stored_operation += moved_operation.properties
        }
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class SchemaChangeDeleteLoadsOfBranchQuery(Query):
    """Delete the schema changes of a branch that are not staged with their operations, and their loads with the steps and records of each.

    The staged schema change of the branch is kept with its operations and its impact. It runs in one transaction, so
    it is for a branch that holds few schema changes. A step of a merge or of an impact that is linked to one of the
    deleted schema changes is kept and loses that edge.
    """

    name = "schema-change-delete-loads-of-branch"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name})
        WHERE schema_change.status <> $staged_status
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(step:%(step_label)s)
                <-[:%(application_has_step)s]-(load:%(application_label)s {target_branch: $branch_name})
            CALL (step) {
                MATCH (step)-[:%(step_has_migration)s|%(step_has_validation)s]->(record)
                DETACH DELETE record
            }
            DETACH DELETE step, load
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
            DETACH DELETE operation
        }
        DETACH DELETE schema_change
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class SchemaChangeAppliedCreateQuery(Query):
    """Create an applied schema change with its operations and no step, linked to its parent when it has one."""

    name = "schema-change-applied-create"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = True

    def __init__(
        self,
        schema_change_properties: RecordProperties,
        operation_properties: Sequence[RecordProperties],
        parent_id: str | None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["schema_change"] = schema_change_properties
        self.params["operations"] = list(operation_properties)
        self.params["parent_id"] = parent_id
        if parent_id is not None:
            self.add_to_query("MATCH (parent:%(schema_change_label)s {uuid: $parent_id})" % CYPHER_NAMES)
        self.add_to_query("CREATE (schema_change:%(schema_change_label)s $schema_change)" % CYPHER_NAMES)
        if parent_id is not None:
            self.add_to_query("CREATE (schema_change)-[:%(has_parent)s]->(parent)" % CYPHER_NAMES)
        query = (
            """
        WITH schema_change
        CALL (schema_change) {
            UNWIND $operations AS operation
            CREATE (stored_operation:%(operation_label)s)
            SET stored_operation = operation
            CREATE (schema_change)-[:%(has_operation)s]->(stored_operation)
        }
        RETURN schema_change.uuid AS schema_change_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id"]

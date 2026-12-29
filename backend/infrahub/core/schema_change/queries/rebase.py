from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeApplicationType, SchemaChangeStatus

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.schema_change.record_serializer import RecordProperties


LOAD_APPLICATION_TYPES = (SchemaChangeApplicationType.LOAD, SchemaChangeApplicationType.APPLY)
"""The types of an application that applied one schema change to the branch that holds it, and that is deleted with it."""

DELETE_SCHEMA_CHANGE_WITH_ITS_LOADS = (
    """
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(step:%(step_label)s)
                <-[:%(application_has_step)s]-(load:%(application_label)s)
            WHERE load.application_type IN $load_application_types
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
"""Delete each `schema_change` with its operations, and its loads with the steps and the records of each.

It needs the parameter `load_application_types`. A step of another application, or of an impact, that is linked to the
schema change is kept and loses that edge.
"""


class SchemaChangeRewriteQuery(Query):
    """Set the summary, the version, the parent and the operations of applied schema changes of a branch.

    An operation whose stored position is not given is deleted, with its edges to the records that it caused. A schema
    change that is not stored, that belongs to another branch or that is not applied is left as it is.
    """

    name = "schema-change-rewrite"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, schema_changes: Sequence[Mapping[str, object]], **kwargs: Any) -> None:
        """Build the query.

        Args:
            schema_changes: Each schema change as its `schema_change_id`, its `summary`, its `version`, its `parent_id`
                or none, and `operations`, a list of the `stored_position` of an operation and the `properties` to set
                on it.

        """
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["schema_changes"] = [dict(schema_change) for schema_change in schema_changes]
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value
        # No index holds `position`, so each stored operation of a schema change is looked up in the list given.
        query = (
            """
        UNWIND $schema_changes AS rewritten
        MATCH (schema_change:%(schema_change_label)s {uuid: rewritten.schema_change_id})
        WHERE schema_change.branch = $branch_name AND schema_change.status = $applied_status
        SET schema_change.summary = rewritten.summary,
            schema_change.version = rewritten.version
        WITH schema_change, rewritten
        CALL (schema_change, rewritten) {
            MATCH (schema_change)-[:%(has_operation)s]->(stored_operation:%(operation_label)s)
            WITH stored_operation,
                [item IN rewritten.operations WHERE item.stored_position = stored_operation.position][0] AS kept
            CALL (stored_operation, kept) {
                WITH stored_operation, kept
                WHERE kept IS NOT NULL
                SET stored_operation += kept.properties
            }
            CALL (stored_operation, kept) {
                WITH stored_operation, kept
                WHERE kept IS NULL
                DETACH DELETE stored_operation
            }
        }
        CALL (schema_change) {
            MATCH (schema_change)-[parent_edge:%(has_parent)s]->(:%(schema_change_label)s)
            DELETE parent_edge
        }
        CALL (schema_change, rewritten) {
            MATCH (parent:%(schema_change_label)s {uuid: rewritten.parent_id})
            CREATE (schema_change)-[:%(has_parent)s]->(parent)
        }
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)


class SchemaChangeDeleteAppliedQuery(Query):
    """Delete the applied schema changes of a branch that are given, with their operations and their loads.

    It runs in one transaction, so it is for a branch that holds few schema changes. A step of a merge, of a rebase or
    of an impact that is linked to one of them is kept and loses that edge.
    """

    name = "schema-change-delete-applied"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, schema_change_ids: Sequence[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["schema_change_ids"] = list(schema_change_ids)
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value
        self.params["load_application_types"] = [application_type.value for application_type in LOAD_APPLICATION_TYPES]
        self.add_to_query(
            """
        UNWIND $schema_change_ids AS schema_change_id
        MATCH (schema_change:%(schema_change_label)s {uuid: schema_change_id})
        WHERE schema_change.branch = $branch_name AND schema_change.status = $applied_status
        """
            % CYPHER_NAMES
        )
        self.add_to_query(DELETE_SCHEMA_CHANGE_WITH_ITS_LOADS)


class SchemaChangeDeleteLoadsOfBranchQuery(Query):
    """Delete the schema changes of a branch that are not staged with their operations, and their loads with the steps and records of each.

    The staged schema change of the branch is kept with its operations and its impact. It runs in one transaction, so
    it is for a branch that holds few schema changes. A step of a merge, of a rebase or of an impact that is linked to
    one of the deleted schema changes is kept and loses that edge.
    """

    name = "schema-change-delete-loads-of-branch"
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["load_application_types"] = [application_type.value for application_type in LOAD_APPLICATION_TYPES]
        self.add_to_query(
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name})
        WHERE schema_change.status <> $staged_status
        """
            % CYPHER_NAMES
        )
        self.add_to_query(DELETE_SCHEMA_CHANGE_WITH_ITS_LOADS)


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

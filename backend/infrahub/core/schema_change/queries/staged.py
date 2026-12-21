from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeApplicationType,
    SchemaChangeStatus,
)
from infrahub.core.schema_change.queries.properties import record_properties, record_property_list

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from infrahub.core.query import CypherValue
    from infrahub.core.schema_change.record_serializer import RecordProperties


DELETE_IMPACT_SUBQUERY = (
    """
        CALL (schema_change) {
            MATCH (schema_change)<-[:%(impact_has_schema_change)s]-(impact:%(impact_label)s)
            SET impact._write_lock = true
            REMOVE impact._write_lock
            WITH impact
            CALL (impact) {
                MATCH (impact)-[:%(impact_has_step)s]->(impact_step:%(step_label)s)
                CALL (impact_step) {
                    MATCH (impact_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(impact_record)
                    DETACH DELETE impact_record
                }
                DETACH DELETE impact_step
            }
            DETACH DELETE impact
        }
        """
    % CYPHER_NAMES
)
"""Deletes the impact of the schema change bound to `schema_change`, with its steps and their records.

The impact is written before its steps are matched, because a statement that changes the impact holds its lock until it
commits and only a match after that wait reads the steps it created.
"""


@dataclass(frozen=True)
class SchemaChangeStageQueryResult:
    schema_change_id: str
    impact_id: str


class SchemaChangeStageQuery(Query):
    """Replace the staged schema change of a branch by a new one, each with its operations and its impact.

    The staged schema change that the branch holds is deleted first, and its impact with its steps and their
    migration and validation records, and each application of an apply that holds a step of it, with the steps of
    that application and their records. A branch without a staged schema change only gets the new records. A staged
    schema change that has a running application of an apply gives no row, and then nothing is deleted or created.
    """

    name = "schema-change-stage"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(
        self,
        branch_name: str,
        schema_change_properties: RecordProperties,
        operation_properties: Sequence[RecordProperties],
        impact_properties: RecordProperties,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        self.params["schema_change"] = schema_change_properties
        self.params["operations"] = list(operation_properties)
        self.params["impact"] = impact_properties
        # The schema change is written before its impact, and the impact before its steps are matched, because a
        # completion holds both locks until it commits and only a match after that wait reads the step it created.
        # The schema change is matched again after its lock, because only a new match reads the status then committed.
        query = """
        CALL () {
            OPTIONAL MATCH (candidate:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
            SET candidate._write_lock = true
            REMOVE candidate._write_lock
            WITH collect(candidate.uuid) AS locked_ids
            OPTIONAL MATCH (replaced:%(schema_change_label)s)
            WHERE replaced.uuid IN locked_ids AND replaced.status = $staged_status
            RETURN collect(replaced) AS replaced_changes
        }
        CALL (replaced_changes) {
            UNWIND replaced_changes AS replaced
            MATCH (replaced)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(running_apply:%(application_label)s)
            WHERE running_apply.application_type = $apply_type
            AND running_apply.status = $running_application_status
            RETURN count(running_apply) AS nbr_running_applies
        }
        WITH replaced_changes, nbr_running_applies
        WHERE nbr_running_applies = 0
        CALL (replaced_changes) {
            UNWIND replaced_changes AS schema_change
            %(delete_impact)s
            CALL (schema_change) {
                MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                    <-[:%(application_has_step)s]-(replaced_apply:%(application_label)s)
                WHERE replaced_apply.application_type = $apply_type
                WITH DISTINCT replaced_apply
                CALL (replaced_apply) {
                    MATCH (replaced_apply)-[:%(application_has_step)s]->(apply_step:%(step_label)s)
                    CALL (apply_step) {
                        MATCH (apply_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(apply_record)
                        DETACH DELETE apply_record
                    }
                    DETACH DELETE apply_step
                }
                DETACH DELETE replaced_apply
            }
            CALL (schema_change) {
                MATCH (schema_change)-[:%(has_operation)s]->(replaced_operation:%(operation_label)s)
                DETACH DELETE replaced_operation
            }
            DETACH DELETE schema_change
        }
        CREATE (schema_change:%(schema_change_label)s $schema_change)
        CREATE (impact:%(impact_label)s $impact)
        CREATE (impact)-[:%(impact_has_schema_change)s]->(schema_change)
        WITH schema_change, impact
        CALL (schema_change) {
            UNWIND $operations AS operation
            CREATE (stored_operation:%(operation_label)s)
            SET stored_operation = operation
            CREATE (schema_change)-[:%(has_operation)s]->(stored_operation)
        }
        RETURN schema_change.uuid AS schema_change_id, impact.uuid AS impact_id
        """ % {**CYPHER_NAMES, "delete_impact": DELETE_IMPACT_SUBQUERY}
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "impact_id"]

    def get_data(self) -> SchemaChangeStageQueryResult | None:
        """Return the IDs of the records created, or none when an apply of the replaced schema change is running."""
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeStageQueryResult(
            schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
            impact_id=result.get_as_type(label="impact_id", return_type=str),
        )


@dataclass(frozen=True)
class SchemaChangeStagedQueryResult:
    schema_change: Mapping[str, CypherValue]
    operations: tuple[Mapping[str, CypherValue], ...]
    running_apply_at: str | None


class SchemaChangeStagedQuery(Query):
    """Return the staged schema change of a branch with its operations, and the time of the apply of it that is running.

    The operations come in the order of their position. The time is that of a running application of an apply that
    holds a step of the schema change, or none. A branch that holds more than one staged schema change gives the one
    created last.
    """

    name = "schema-change-staged"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
        WITH schema_change
        ORDER BY schema_change.created_at DESC, schema_change.uuid DESC
        LIMIT 1
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
            WITH operation
            ORDER BY operation.position
            RETURN collect(operation {.*}) AS operations
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(apply:%(application_label)s)
            WHERE apply.application_type = $apply_type AND apply.status = $running_application_status
            RETURN max(apply.at) AS running_apply_at
        }
        RETURN schema_change {.*} AS schema_change, operations, running_apply_at
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change", "operations", "running_apply_at"]

    def get_data(self) -> SchemaChangeStagedQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeStagedQueryResult(
            schema_change=record_properties(value=result.get(label="schema_change"), label="schema_change"),
            operations=record_property_list(value=result.get(label="operations"), label="operations"),
            running_apply_at=result.get_as_optional_type(label="running_apply_at", return_type=str),
        )


@dataclass(frozen=True)
class SchemaChangeStagedVersionQueryResult:
    stored_schema_hash: str
    """The schema hash that the branch stores, as JSON text."""

    default_branch_schema_hash: str | None
    """The schema hash that the default branch stores, as JSON text; none when the database does not hold it."""

    schema_change_id: str | None


class SchemaChangeStagedVersionQuery(Query):
    """Return the schema hashes that a branch and the default branch store, and the ID of the branch's staged schema change.

    A branch that is being deleted gives no row. A branch that holds more than one staged schema change gives the one
    created last, in the order of the read of the staged schema change.
    """

    name = "schema-change-staged-version"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, default_branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["default_branch_name"] = default_branch_name
        self.params["deleting_status"] = BranchStatus.DELETING.value
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        query = (
            """
        MATCH (branch:Branch {name: $branch_name})
        WHERE branch.status <> $deleting_status
        OPTIONAL MATCH (default_branch:Branch {name: $default_branch_name})
        RETURN branch.schema_hash AS stored_schema_hash,
            default_branch.schema_hash AS default_branch_schema_hash,
            head(COLLECT {
                MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $staged_status})
                RETURN schema_change.uuid AS schema_change_id
                ORDER BY schema_change.created_at DESC, schema_change_id DESC
                LIMIT 1
            }) AS schema_change_id
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["stored_schema_hash", "default_branch_schema_hash", "schema_change_id"]

    def get_data(self) -> SchemaChangeStagedVersionQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeStagedVersionQueryResult(
            stored_schema_hash=result.get_as_type(label="stored_schema_hash", return_type=str),
            default_branch_schema_hash=result.get_as_optional_type(label="default_branch_schema_hash", return_type=str),
            schema_change_id=result.get_as_optional_type(label="schema_change_id", return_type=str),
        )


class SchemaChangeStagedDiscardQuery(Query):
    """Delete a schema change staged on a branch with its operations, its impact and the applies of it.

    The impact is deleted with its steps and their migration and validation records, and so is each application of an
    apply that holds a step of the schema change. A schema change that is not the one staged on the branch, or that has
    a running application of an apply, is not matched, and then nothing is deleted.
    """

    name = "schema-change-staged-discard"
    type = QueryType.WRITE
    insert_return = False
    raise_error_if_empty = False

    def __init__(self, branch_name: str, schema_change_id: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["branch_name"] = branch_name
        self.params["schema_change_id"] = schema_change_id
        self.params["staged_status"] = SchemaChangeStatus.STAGED.value
        self.params["apply_type"] = SchemaChangeApplicationType.APPLY.value
        self.params["running_application_status"] = SchemaChangeApplicationStatus.RUNNING.value
        # Each lock is taken before the records behind it are matched, and the schema change is matched again after
        # its lock, because a statement that changes either holds that lock until it commits.
        query = """
        MATCH (candidate:%(schema_change_label)s {uuid: $schema_change_id})
        WHERE candidate.branch = $branch_name AND candidate.status = $staged_status
        SET candidate._write_lock = true
        REMOVE candidate._write_lock
        WITH candidate.uuid AS locked_id
        MATCH (schema_change:%(schema_change_label)s {uuid: locked_id})
        WHERE schema_change.status = $staged_status
        AND NOT EXISTS {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(running_apply:%(application_label)s)
            WHERE running_apply.application_type = $apply_type
            AND running_apply.status = $running_application_status
        }
        %(delete_impact)s
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(:%(step_label)s)
                <-[:%(application_has_step)s]-(apply:%(application_label)s)
            WHERE apply.application_type = $apply_type
            WITH DISTINCT apply
            CALL (apply) {
                MATCH (apply)-[:%(application_has_step)s]->(apply_step:%(step_label)s)
                CALL (apply_step) {
                    MATCH (apply_step)-[:%(step_has_migration)s|%(step_has_validation)s]->(apply_record)
                    DETACH DELETE apply_record
                }
                DETACH DELETE apply_step
            }
            DETACH DELETE apply
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
            DETACH DELETE operation
        }
        DETACH DELETE schema_change
        RETURN locked_id AS discarded_id
        """ % {**CYPHER_NAMES, "delete_impact": DELETE_IMPACT_SUBQUERY}
        self.add_to_query(query)
        self.return_labels = ["discarded_id"]

    def get_data(self) -> bool:
        """Return whether the staged schema change was deleted."""
        return self.get_result() is not None

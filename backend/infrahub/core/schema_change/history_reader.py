from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.models import CausedMigration, CausedValidation

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from infrahub.core.query import CypherValue, QueryResult
    from infrahub.core.schema_change.enums import SchemaChangeStatus
    from infrahub.core.schema_change.models import (
        SchemaChange,
        SchemaChangeApplication,
        SchemaChangeStep,
        SchemaOperationMigrationLink,
    )
    from infrahub.core.schema_change.operations import SchemaOperation
    from infrahub.core.schema_change.record_serializer import SchemaChangeRecordSerializer
    from infrahub.database import InfrahubDatabase

type StoredProperties = Mapping[str, CypherValue]


def _properties(value: CypherValue, label: str) -> StoredProperties:
    if not isinstance(value, dict):
        raise ValueError(f"The column {label} does not hold the properties of a record")
    return value


def _optional_properties(value: CypherValue, label: str) -> StoredProperties | None:
    if value is None:
        return None
    return _properties(value=value, label=label)


def _property_list(result: QueryResult, label: str) -> tuple[StoredProperties, ...]:
    return tuple(_properties(value=item, label=label) for item in result.get_list(label=label))


def _property_values(value: CypherValue, label: str) -> tuple[StoredProperties, ...]:
    if not isinstance(value, list):
        raise ValueError(f"The column {label} does not hold a list of properties")
    return tuple(_properties(value=item, label=label) for item in value)


@dataclass(frozen=True)
class SchemaChangeListQueryResult:
    schema_change: StoredProperties
    parent: StoredProperties | None


class SchemaChangeListQuery(Query):
    """Return one page of the schema changes of a branch, the most recently applied first, among the IDs and the statuses given.

    A schema change that is not applied is ordered by the time it was created.
    """

    name = "schema-change-list"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(
        self,
        branch_name: str,
        statuses: Sequence[SchemaChangeStatus] | None,
        limit: int,
        ids: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.limit = limit
        self.statuses = statuses
        self.ids = ids
        self.params["branch_name"] = branch_name
        if statuses is not None:
            self.params["statuses"] = [status.value for status in statuses]
        if ids is not None:
            self.params["ids"] = ids

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["page_offset"] = self.offset or 0
        self.params["page_limit"] = self.limit

        if self.ids is not None:
            # The ID index reads only the schema changes requested, where the branch index reads every one of the branch.
            self.add_to_query(
                """
            MATCH (schema_change:%(schema_change_label)s)
            USING INDEX schema_change:%(schema_change_label)s(uuid)
            WHERE schema_change.uuid IN $ids AND schema_change.branch = $branch_name
            """
                % CYPHER_NAMES
            )
            if self.statuses is not None:
                self.add_to_query("AND schema_change.status IN $statuses")
        else:
            self.add_to_query("MATCH (schema_change:%(schema_change_label)s {branch: $branch_name})" % CYPHER_NAMES)
            if self.statuses is not None:
                self.add_to_query("WHERE schema_change.status IN $statuses")
        query = (
            """
        WITH schema_change
        ORDER BY coalesce(schema_change.applied_at, schema_change.created_at) DESC, schema_change.uuid DESC
        SKIP $page_offset
        LIMIT $page_limit
        OPTIONAL MATCH (schema_change)-[:%(has_parent)s]->(parent:%(schema_change_label)s)
        RETURN schema_change {.*} AS schema_change_record, parent {.*} AS parent_record
        ORDER BY coalesce(schema_change.applied_at, schema_change.created_at) DESC, schema_change.uuid DESC
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_record", "parent_record"]

    def get_data(self) -> Generator[SchemaChangeListQueryResult]:
        for result in self.get_results():
            yield SchemaChangeListQueryResult(
                schema_change=_properties(value=result.get(label="schema_change_record"), label="schema_change_record"),
                parent=_optional_properties(value=result.get(label="parent_record"), label="parent_record"),
            )


class SchemaChangeCountQuery(Query):
    """Count the schema changes of a branch, with optional ID and status filters."""

    name = "schema-change-count"
    type = QueryType.READ
    insert_return = False

    def __init__(
        self,
        branch_name: str,
        statuses: Sequence[SchemaChangeStatus] | None,
        ids: list[str] | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)
        self.limit = 1
        self.statuses = statuses
        self.ids = ids
        self.params["branch_name"] = branch_name
        if statuses is not None:
            self.params["statuses"] = [status.value for status in statuses]
        if ids is not None:
            self.params["ids"] = ids

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        if self.ids is not None:
            # The ID index reads only the schema changes requested, where the branch index reads every one of the branch.
            self.add_to_query(
                """
            MATCH (schema_change:%(schema_change_label)s)
            USING INDEX schema_change:%(schema_change_label)s(uuid)
            WHERE schema_change.uuid IN $ids AND schema_change.branch = $branch_name
            """
                % CYPHER_NAMES
            )
            if self.statuses is not None:
                self.add_to_query("AND schema_change.status IN $statuses")
        else:
            self.add_to_query("MATCH (schema_change:%(schema_change_label)s {branch: $branch_name})" % CYPHER_NAMES)
            if self.statuses is not None:
                self.add_to_query("WHERE schema_change.status IN $statuses")
        self.add_to_query("RETURN count(schema_change) AS count")
        self.return_labels = ["count"]

    def get_data(self) -> int:
        result = self.get_result()
        if result is None:
            return 0
        return result.get_as_type(label="count", return_type=int)


@dataclass(frozen=True)
class RecordPageQueryResult:
    parent_id: str
    """The `uuid` of the schema change, application, impact or step that the records belong to."""

    count: int
    records: tuple[StoredProperties, ...]


class RecordPageQuery(Query):
    """Return one page of the child records of each parent of a set, with the number of child records of each parent.

    A subclass states the pattern of its records in `cypher`, which returns the columns `parent_id`, `count` and
    `records`.
    """

    type = QueryType.READ
    insert_return = False
    insert_limit = False
    cypher: str

    def __init__(self, parent_ids: Sequence[str], limit: int, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.limit = limit
        self.params["parent_ids"] = list(parent_ids)

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        self.params["page_offset"] = self.offset or 0
        self.params["page_limit"] = self.limit
        self.add_to_query(self.cypher % CYPHER_NAMES)
        self.return_labels = ["parent_id", "count", "records"]

    def get_data(self) -> Generator[RecordPageQueryResult]:
        for result in self.get_results():
            yield RecordPageQueryResult(
                parent_id=result.get_as_type(label="parent_id", return_type=str),
                count=result.get_as_type(label="count", return_type=int),
                records=_property_list(result=result, label="records"),
            )


class SchemaChangeOperationPageQuery(RecordPageQuery):
    """Return one page of the operations of each schema change of a set, in the order of position."""

    name = "schema-change-operation-page"
    cypher = """
        MATCH (schema_change:%(schema_change_label)s)
        WHERE schema_change.uuid IN $parent_ids
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(counted:%(operation_label)s)
            RETURN count(counted) AS count
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(has_operation)s]->(stored_operation:%(operation_label)s)
            WITH stored_operation
            ORDER BY stored_operation.position
            SKIP $page_offset
            LIMIT $page_limit
            RETURN collect(stored_operation {.*}) AS records
        }
        RETURN schema_change.uuid AS parent_id, count, records
        """


class SchemaChangeStepWithApplicationPageQuery(RecordPageQuery):
    """Return one page of the steps of each schema change of a set, each with the application that holds it.

    The page and the count read only the steps of an application, so they leave out the steps of an impact. A page
    is in the order of the `at` of the application of each step, then the `uuid` of the application, then the
    position of the step. Each record holds the properties of the step under `step` and those of its application
    under `application`.
    """

    name = "schema-change-step-with-application-page"
    cypher = """
        MATCH (schema_change:%(schema_change_label)s)
        WHERE schema_change.uuid IN $parent_ids
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(counted:%(step_label)s)
                <-[:%(application_has_step)s]-(:%(application_label)s)
            RETURN count(counted) AS count
        }
        CALL (schema_change) {
            MATCH (schema_change)-[:%(schema_change_has_step)s]->(step:%(step_label)s)
                <-[:%(application_has_step)s]-(application:%(application_label)s)
            WITH step, application
            ORDER BY application.at, application.uuid, step.position
            SKIP $page_offset
            LIMIT $page_limit
            RETURN collect({step: step {.*}, application: application {.*}}) AS records
        }
        RETURN schema_change.uuid AS parent_id, count, records
        """


class SchemaChangeStepPageQuery(RecordPageQuery):
    """Return one page of the steps of each application of a set, in the order of position."""

    name = "schema-change-step-page"
    cypher = """
        MATCH (application:%(application_label)s)
        WHERE application.uuid IN $parent_ids
        CALL (application) {
            MATCH (application)-[:%(application_has_step)s]->(counted:%(step_label)s)
            RETURN count(counted) AS count
        }
        CALL (application) {
            MATCH (application)-[:%(application_has_step)s]->(step:%(step_label)s)
            WITH step
            ORDER BY step.position, step.uuid
            SKIP $page_offset
            LIMIT $page_limit
            RETURN collect(step {.*}) AS records
        }
        RETURN application.uuid AS parent_id, count, records
        """


class SchemaChangeImpactStepPageQuery(RecordPageQuery):
    """Return one page of the steps of each impact of a set, in the order of position."""

    name = "schema-change-impact-step-page"
    cypher = """
        MATCH (impact:%(impact_label)s)
        WHERE impact.uuid IN $parent_ids
        CALL (impact) {
            MATCH (impact)-[:%(impact_has_step)s]->(counted:%(step_label)s)
            RETURN count(counted) AS count
        }
        CALL (impact) {
            MATCH (impact)-[:%(impact_has_step)s]->(step:%(step_label)s)
            WITH step
            ORDER BY step.position, step.uuid
            SKIP $page_offset
            LIMIT $page_limit
            RETURN collect(step {.*}) AS records
        }
        RETURN impact.uuid AS parent_id, count, records
        """


class SchemaChangeMigrationPageQuery(RecordPageQuery):
    """Return one page of the migration records of each step of a set, in the order of position, with their causes.

    Each record is returned as its properties under `record` and the position and cause of each operation that
    caused it under `causes`, in the order of position.
    """

    name = "schema-change-migration-page"
    cypher = """
        MATCH (step:%(step_label)s)
        WHERE step.uuid IN $parent_ids
        CALL (step) {
            MATCH (step)-[:%(step_has_migration)s]->(counted:%(migration_label)s)
            RETURN count(counted) AS count
        }
        CALL (step) {
            MATCH (step)-[:%(step_has_migration)s]->(record:%(migration_label)s)
            WITH record
            ORDER BY record.position, record.uuid
            SKIP $page_offset
            LIMIT $page_limit
            CALL (record) {
                MATCH (stored_operation:%(operation_label)s)-[link:%(caused_migration)s]->(record)
                WITH stored_operation, link
                ORDER BY stored_operation.position
                RETURN collect({position: stored_operation.position, cause: link.cause}) AS causes
            }
            WITH record, causes
            ORDER BY record.position, record.uuid
            RETURN collect({record: record {.*}, causes: causes}) AS records
        }
        RETURN step.uuid AS parent_id, count, records
        """


class SchemaChangeStepValidationPageQuery(RecordPageQuery):
    """Return one page of the validation records of each step of a set, in the order of position.

    The records are returned with their total of failing nodes and without the properties that store their failing
    nodes, so that a page does not read the stored IDs and details of every record. Each record is returned as those
    properties under `record` and the position and cause of each operation that caused it under `causes`, in the
    order of position. With a constraint name, the page and the count read only the records of that constraint.
    """

    name = "schema-change-step-validation-page"
    cypher = """
        MATCH (step:%(step_label)s)
        WHERE step.uuid IN $parent_ids
        CALL (step) {
            MATCH (step)-[:%(step_has_validation)s]->(counted:%(validation_label)s)
            WHERE $constraint_name IS NULL OR counted.constraint_name = $constraint_name
            RETURN count(counted) AS count
        }
        CALL (step) {
            MATCH (step)-[:%(step_has_validation)s]->(record:%(validation_label)s)
            WHERE $constraint_name IS NULL OR record.constraint_name = $constraint_name
            WITH record
            ORDER BY record.position, record.uuid
            SKIP $page_offset
            LIMIT $page_limit
            CALL (record) {
                MATCH (stored_operation:%(operation_label)s)-[link:%(caused_validation)s]->(record)
                WITH stored_operation, link
                ORDER BY stored_operation.position
                RETURN collect({position: stored_operation.position, cause: link.cause}) AS causes
            }
            WITH record, causes
            ORDER BY record.position, record.uuid
            RETURN collect({
                record: record {
                    .uuid, .position, .constraint_name, .path_type, .schema_kind, .field_name, .property_name, .result,
                    .error, .failing_nodes_total, .created_at
                },
                causes: causes
            }) AS records
        }
        RETURN step.uuid AS parent_id, count, records
        """

    def __init__(self, parent_ids: Sequence[str], limit: int, constraint_name: str | None, **kwargs: Any) -> None:
        super().__init__(parent_ids=parent_ids, limit=limit, **kwargs)
        self.params["constraint_name"] = constraint_name


class SchemaChangeApplicationValidationPageQuery(RecordPageQuery):
    """Return one page of the validation records that hang from each application of a set, in the order of position.

    The records are returned with their total of failing nodes and without the properties that store their failing
    nodes, so that a page does not read the stored IDs and details of every record. Each record is returned as those
    properties under `record` and the position and cause of each operation that caused it under `causes`, in the
    order of position.
    """

    name = "schema-change-application-validation-page"
    cypher = """
        MATCH (application:%(application_label)s)
        WHERE application.uuid IN $parent_ids
        CALL (application) {
            MATCH (application)-[:%(application_has_validation)s]->(counted:%(validation_label)s)
            RETURN count(counted) AS count
        }
        CALL (application) {
            MATCH (application)-[:%(application_has_validation)s]->(record:%(validation_label)s)
            WITH record
            ORDER BY record.position, record.uuid
            SKIP $page_offset
            LIMIT $page_limit
            CALL (record) {
                MATCH (stored_operation:%(operation_label)s)-[link:%(caused_validation)s]->(record)
                WITH stored_operation, link
                ORDER BY stored_operation.position
                RETURN collect({position: stored_operation.position, cause: link.cause}) AS causes
            }
            WITH record, causes
            ORDER BY record.position, record.uuid
            RETURN collect({
                record: record {
                    .uuid, .position, .constraint_name, .path_type, .schema_kind, .field_name, .property_name, .result,
                    .error, .failing_nodes_total, .created_at
                },
                causes: causes
            }) AS records
        }
        RETURN application.uuid AS parent_id, count, records
        """


class SchemaChangeImpactValidationPageQuery(RecordPageQuery):
    """Page the validations of data changes for each impact, leaving failing nodes for the permission filter."""

    name = "schema-change-impact-validation-page"
    cypher = """
        MATCH (impact:%(impact_label)s)
        WHERE impact.uuid IN $parent_ids
        CALL (impact) {
            MATCH (impact)-[:%(impact_has_validation)s]->(counted:%(validation_label)s)
            RETURN count(counted) AS count
        }
        CALL (impact) {
            MATCH (impact)-[:%(impact_has_validation)s]->(record:%(validation_label)s)
            WITH record
            ORDER BY record.position, record.uuid
            SKIP $page_offset
            LIMIT $page_limit
            RETURN collect({
                record: record {
                    .uuid, .position, .constraint_name, .path_type, .schema_kind, .field_name, .property_name, .result,
                    .error, .failing_nodes_total, .created_at
                },
                causes: []
            }) AS records
        }
        RETURN impact.uuid AS parent_id, count, records
        """


@dataclass(frozen=True)
class SchemaChangeFailingNodesQueryResult:
    validation_id: str
    total: int
    node_ids: tuple[str, ...]
    details: tuple[str, ...]


class SchemaChangeFailingNodesQuery(Query):
    """Return the total of failing nodes of each validation record of a set, with the IDs and the details that it stores."""

    name = "schema-change-validation-failing-nodes"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, validation_ids: Sequence[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["validation_ids"] = list(validation_ids)
        query = (
            """
        MATCH (record:%(validation_label)s)
        WHERE record.uuid IN $validation_ids
        RETURN record.uuid AS validation_id, record.failing_nodes_total AS total,
            record.failing_node_ids AS node_ids, record.failing_node_details AS details
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["validation_id", "total", "node_ids", "details"]

    def get_data(self) -> Generator[SchemaChangeFailingNodesQueryResult]:
        for result in self.get_results():
            yield SchemaChangeFailingNodesQueryResult(
                validation_id=result.get_as_type(label="validation_id", return_type=str),
                total=result.get_as_type(label="total", return_type=int),
                node_ids=tuple(result.get_as_list_of_type(label="node_ids", return_type=str)),
                details=tuple(result.get_as_list_of_type(label="details", return_type=str)),
            )


@dataclass(frozen=True)
class SchemaChangeImpactRecordKindsQueryResult:
    impact_id: str
    kinds: tuple[str, ...]


class SchemaChangeImpactRecordKindsQuery(Query):
    """Return, for each impact of a set, the kinds that the migration and validation records of its steps name."""

    name = "schema-change-impact-record-kinds"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, impact_ids: Sequence[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["impact_ids"] = list(impact_ids)
        query = (
            """
        MATCH (impact:%(impact_label)s)
        WHERE impact.uuid IN $impact_ids
        CALL (impact) {
            MATCH (impact)-[:%(impact_has_step)s]->(:%(step_label)s)
                -[:%(step_has_migration)s|%(step_has_validation)s]->(record)
            RETURN collect(DISTINCT record.schema_kind) AS kinds
        }
        RETURN impact.uuid AS impact_id, kinds
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["impact_id", "kinds"]

    def get_data(self) -> Generator[SchemaChangeImpactRecordKindsQueryResult]:
        for result in self.get_results():
            yield SchemaChangeImpactRecordKindsQueryResult(
                impact_id=result.get_as_type(label="impact_id", return_type=str),
                kinds=tuple(result.get_as_list_of_type(label="kinds", return_type=str)),
            )


@dataclass(frozen=True)
class SchemaChangeStepSchemaChangeQueryResult:
    step_id: str
    schema_change: StoredProperties


class SchemaChangeStepSchemaChangeQuery(Query):
    """Return the schema change that each step of a set is linked to; a step that is linked to none gives no row."""

    name = "schema-change-step-schema-change"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, step_ids: Sequence[str], **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.params["step_ids"] = list(step_ids)
        query = (
            """
        MATCH (step:%(step_label)s)
        WHERE step.uuid IN $step_ids
        MATCH (schema_change:%(schema_change_label)s)-[:%(schema_change_has_step)s]->(step)
        RETURN step.uuid AS step_id, schema_change {.*} AS schema_change_record
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["step_id", "schema_change_record"]

    def get_data(self) -> Generator[SchemaChangeStepSchemaChangeQueryResult]:
        for result in self.get_results():
            yield SchemaChangeStepSchemaChangeQueryResult(
                step_id=result.get_as_type(label="step_id", return_type=str),
                schema_change=_properties(value=result.get(label="schema_change_record"), label="schema_change_record"),
            )


@dataclass(frozen=True)
class StoredMigrationLink:
    link: StoredProperties
    """The properties of the edge from the operation to the migration record."""

    migration: StoredProperties
    causes: tuple[StoredProperties, ...]
    """The position and the cause of each operation that caused the migration record."""


@dataclass(frozen=True)
class SchemaOperationMigrationPageQueryResult:
    schema_change_id: str
    position: int
    count: int
    links: tuple[StoredMigrationLink, ...]


def _stored_link(value: CypherValue) -> StoredMigrationLink:
    columns = _properties(value=value, label="links")
    return StoredMigrationLink(
        link=_properties(value=columns.get("link"), label="links"),
        migration=_properties(value=columns.get("migration"), label="links"),
        causes=_property_values(value=columns.get("causes"), label="links"),
    )


class SchemaOperationMigrationPageQuery(Query):
    """Return one page of the migration records that each operation of a set caused, with the number of them.

    The operations are given as the positions of each schema change. The page and the count read the records that
    hang from a step of an application, then the planned records of the impact of the schema change, which hang
    from a step of that impact; a record of another impact is left out. A page holds the records of the applications
    first, in the order of the `at` of the application of each record, then the `uuid` of the application, then the
    position of the step, then the position of the record; then those of the impact, in the order of the position
    of the step, then the position of the record. Each record comes with the position and cause of every operation
    that caused it, in the order of position.
    """

    name = "schema-operation-migration-page"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, operation_positions: Mapping[str, Sequence[int]], limit: int, **kwargs: Any) -> None:
        super().__init__(limit=limit, **kwargs)
        self.params["operations"] = [
            {"schema_change_id": schema_change_id, "positions": list(positions)}
            for schema_change_id, positions in operation_positions.items()
        ]
        self.params["page_offset"] = self.offset or 0
        self.params["page_limit"] = self.limit
        # An operation has no index, so the read starts from the index on the `uuid` of its schema change.
        query = (
            """
        UNWIND $operations AS requested
        MATCH (schema_change:%(schema_change_label)s {uuid: requested.schema_change_id})
            -[:%(has_operation)s]->(stored_operation:%(operation_label)s)
        WHERE stored_operation.position IN requested.positions
        CALL (schema_change, stored_operation) {
            CALL (schema_change, stored_operation) {
                MATCH (stored_operation)-[counted:%(caused_migration)s]->(:%(migration_label)s)
                    <-[:%(step_has_migration)s]-(:%(step_label)s)<-[:%(application_has_step)s]-(:%(application_label)s)
                RETURN counted
                UNION ALL
                MATCH (stored_operation)-[counted:%(caused_migration)s]->(:%(migration_label)s)
                    <-[:%(step_has_migration)s]-(:%(step_label)s)<-[:%(impact_has_step)s]-(:%(impact_label)s)
                    -[:%(impact_has_schema_change)s]->(schema_change)
                RETURN counted
            }
            RETURN count(counted) AS count
        }
        CALL (schema_change, stored_operation) {
            CALL (schema_change, stored_operation) {
                MATCH (stored_operation)-[link:%(caused_migration)s]->(record:%(migration_label)s)
                    <-[:%(step_has_migration)s]-(step:%(step_label)s)
                    <-[:%(application_has_step)s]-(application:%(application_label)s)
                RETURN link, record, step, 0 AS holder_order, application.at AS holder_at,
                    application.uuid AS holder_id
                UNION ALL
                MATCH (stored_operation)-[link:%(caused_migration)s]->(record:%(migration_label)s)
                    <-[:%(step_has_migration)s]-(step:%(step_label)s)
                    <-[:%(impact_has_step)s]-(impact:%(impact_label)s)-[:%(impact_has_schema_change)s]->(schema_change)
                RETURN link, record, step, 1 AS holder_order, NULL AS holder_at, impact.uuid AS holder_id
            }
            WITH link, record, step, holder_order, holder_at, holder_id
            ORDER BY holder_order, holder_at, holder_id, step.position, record.position
            SKIP $page_offset
            LIMIT $page_limit
            CALL (record) {
                MATCH (cause_operation:%(operation_label)s)-[cause_link:%(caused_migration)s]->(record)
                WITH cause_operation, cause_link
                ORDER BY cause_operation.position
                RETURN collect({position: cause_operation.position, cause: cause_link.cause}) AS causes
            }
            WITH link, record, step, holder_order, holder_at, holder_id, causes
            ORDER BY holder_order, holder_at, holder_id, step.position, record.position
            RETURN collect({link: link {.*}, migration: record {.*}, causes: causes}) AS links
        }
        RETURN schema_change.uuid AS schema_change_id, stored_operation.position AS position, count, links
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "position", "count", "links"]

    def get_data(self) -> Generator[SchemaOperationMigrationPageQueryResult]:
        for result in self.get_results():
            yield SchemaOperationMigrationPageQueryResult(
                schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
                position=result.get_as_type(label="position", return_type=int),
                count=result.get_as_type(label="count", return_type=int),
                links=tuple(_stored_link(value=item) for item in result.get_list(label="links")),
            )


@dataclass(frozen=True)
class SchemaChangeHistoryEntry:
    schema_change: SchemaChange
    parent: SchemaChange | None


@dataclass(frozen=True)
class SchemaChangeHistoryPage:
    count: int
    """The number of schema changes that match, on all pages."""

    entries: list[SchemaChangeHistoryEntry]


@dataclass(frozen=True)
class StoredSchemaOperation:
    position: int
    operation: SchemaOperation


@dataclass(frozen=True)
class SchemaOperationPage:
    count: int
    """The number of operations of the schema change, on all pages."""

    operations: list[StoredSchemaOperation]


@dataclass(frozen=True)
class SchemaChangeStepWithApplication:
    step: SchemaChangeStep
    application: SchemaChangeApplication


@dataclass(frozen=True)
class SchemaChangeStepWithApplicationPage:
    count: int
    """The number of steps of the schema change in an application, on all pages."""

    steps: list[SchemaChangeStepWithApplication]


@dataclass(frozen=True)
class SchemaChangeStepPage:
    count: int
    """The number of steps of the application or of the impact, on all pages."""

    steps: list[SchemaChangeStep]


@dataclass(frozen=True)
class SchemaChangeMigrationPage:
    count: int
    """The number of migration records of the step, on all pages."""

    migrations: list[CausedMigration]


@dataclass(frozen=True)
class SchemaChangeValidationPage:
    count: int
    """The number of validation records of the step or of the application, on all pages."""

    validations: list[CausedValidation]
    """The failing nodes of each record are read apart."""


@dataclass(frozen=True)
class StoredFailingNodes:
    """The failing nodes that one validation record stores."""

    total: int
    """The number of distinct failing nodes, which can be higher than the number of stored IDs."""

    node_ids: tuple[str, ...]
    details: tuple[str, ...]
    """What the validation reported for the node at the same index of `node_ids`; an empty text for none."""


@dataclass(frozen=True)
class SchemaOperationKey:
    """A stored operation, which its position identifies inside its schema change."""

    schema_change_id: str
    position: int


@dataclass(frozen=True)
class SchemaOperationMigrationPage:
    count: int
    """The number of migration records that the operation caused, on all pages."""

    links: list[SchemaOperationMigrationLink]


class SchemaChangeHistoryReader:
    """The paged reads of the schema change history of a branch.

    The reads for a set of schema changes, applications, steps, validation records or operations return a key for
    each member of the set that is stored: the `uuid` of a schema change, an application, a step or a validation
    record, the ID of the schema change and the position of an operation.
    """

    def __init__(self, db: InfrahubDatabase, serializer: SchemaChangeRecordSerializer) -> None:
        self.db = db
        self.serializer = serializer

    async def list_schema_changes(
        self,
        *,
        branch: str,
        limit: int,
        offset: int,
        statuses: Sequence[SchemaChangeStatus] | None = None,
        ids: list[str] | None = None,
    ) -> SchemaChangeHistoryPage:
        """Return one page of the schema changes of a branch, the most recently applied first.

        A schema change that is not applied is listed at the time it was created. `statuses` and `ids`, when given,
        each keep only the schema changes that hold one of their values; an empty list keeps none. An ID of a schema
        change of another branch gives no schema change.
        """
        list_query = await SchemaChangeListQuery.init(
            db=self.db, branch_name=branch, statuses=statuses, ids=ids, limit=limit, offset=offset
        )
        await list_query.execute(db=self.db)

        return SchemaChangeHistoryPage(
            count=await self.count_schema_changes(branch=branch, statuses=statuses, ids=ids),
            entries=[
                SchemaChangeHistoryEntry(
                    schema_change=self.serializer.schema_change_from_properties(properties=row.schema_change),
                    parent=self.serializer.schema_change_from_properties(properties=row.parent)
                    if row.parent is not None
                    else None,
                )
                for row in list_query.get_data()
            ],
        )

    async def count_schema_changes(
        self,
        *,
        branch: str,
        statuses: Sequence[SchemaChangeStatus] | None = None,
        ids: list[str] | None = None,
    ) -> int:
        """Return the number of schema changes of a branch on all pages, among the statuses and the IDs given."""
        count_query = await SchemaChangeCountQuery.init(db=self.db, branch_name=branch, statuses=statuses, ids=ids)
        await count_query.execute(db=self.db)
        return count_query.get_data()

    async def list_operations(
        self, *, schema_change_ids: Sequence[str], limit: int, offset: int
    ) -> dict[str, SchemaOperationPage]:
        """Return one page of the operations of each schema change, in the order of position."""
        query = await SchemaChangeOperationPageQuery.init(
            db=self.db, parent_ids=schema_change_ids, limit=limit, offset=offset
        )
        await query.execute(db=self.db)

        pages: dict[str, SchemaOperationPage] = {}
        for row in query.get_data():
            records = [self.serializer.operation_from_properties(properties=properties) for properties in row.records]
            pages[row.parent_id] = SchemaOperationPage(
                count=row.count,
                operations=[
                    StoredSchemaOperation(
                        position=record.position, operation=self.serializer.record_to_operation(record=record)
                    )
                    for record in records
                ],
            )
        return pages

    async def list_schema_change_steps(
        self, *, schema_change_ids: Sequence[str], limit: int, offset: int
    ) -> dict[str, SchemaChangeStepWithApplicationPage]:
        """Return one page of the steps of each schema change in an application, each with its application.

        A page is in the order of the `at` of the application, then its `uuid`, then the position of the step.
        """
        query = await SchemaChangeStepWithApplicationPageQuery.init(
            db=self.db, parent_ids=schema_change_ids, limit=limit, offset=offset
        )
        await query.execute(db=self.db)
        return {
            row.parent_id: SchemaChangeStepWithApplicationPage(
                count=row.count,
                steps=[
                    SchemaChangeStepWithApplication(
                        step=self.serializer.step_from_properties(
                            properties=_properties(value=record.get("step"), label="records")
                        ),
                        application=self.serializer.application_from_properties(
                            properties=_properties(value=record.get("application"), label="records")
                        ),
                    )
                    for record in row.records
                ],
            )
            for row in query.get_data()
        }

    async def list_steps(
        self, *, parent_ids: Sequence[str], limit: int, offset: int
    ) -> dict[str, SchemaChangeStepPage]:
        """Return one page of the steps of each application, in the order of position."""
        query = await SchemaChangeStepPageQuery.init(db=self.db, parent_ids=parent_ids, limit=limit, offset=offset)
        await query.execute(db=self.db)
        return {
            row.parent_id: SchemaChangeStepPage(
                count=row.count,
                steps=[self.serializer.step_from_properties(properties=properties) for properties in row.records],
            )
            for row in query.get_data()
        }

    async def list_impact_steps(
        self, *, impact_ids: Sequence[str], limit: int, offset: int
    ) -> dict[str, SchemaChangeStepPage]:
        """Return one page of the steps of each impact, in the order of position."""
        query = await SchemaChangeImpactStepPageQuery.init(
            db=self.db, parent_ids=impact_ids, limit=limit, offset=offset
        )
        await query.execute(db=self.db)
        return {
            row.parent_id: SchemaChangeStepPage(
                count=row.count,
                steps=[self.serializer.step_from_properties(properties=properties) for properties in row.records],
            )
            for row in query.get_data()
        }

    async def list_impact_record_kinds(self, *, impact_ids: Sequence[str]) -> dict[str, tuple[str, ...]]:
        """Return the kinds that the migration and validation records of each impact name, in alphabetical order.

        An impact that is stored has a key, with no kind when it has no record.
        """
        query = SchemaChangeImpactRecordKindsQuery(impact_ids=impact_ids)
        await query.execute(db=self.db)
        return {row.impact_id: tuple(sorted(row.kinds)) for row in query.get_data()}

    async def list_step_schema_changes(self, *, step_ids: Sequence[str]) -> dict[str, SchemaChange]:
        """Return the schema change that each step is linked to, by the ID of the step; a step linked to none has no key."""
        query = SchemaChangeStepSchemaChangeQuery(step_ids=step_ids)
        await query.execute(db=self.db)
        return {
            row.step_id: self.serializer.schema_change_from_properties(properties=row.schema_change)
            for row in query.get_data()
        }

    async def list_migrations(
        self, *, step_ids: Sequence[str], limit: int, offset: int
    ) -> dict[str, SchemaChangeMigrationPage]:
        """Return one page of the migration records of each step, in the order of position, each with its causes."""
        query = await SchemaChangeMigrationPageQuery.init(db=self.db, parent_ids=step_ids, limit=limit, offset=offset)
        await query.execute(db=self.db)
        return {
            row.parent_id: SchemaChangeMigrationPage(
                count=row.count,
                migrations=[
                    CausedMigration(
                        migration=self.serializer.migration_from_properties(
                            properties=_properties(value=record.get("record"), label="records")
                        ),
                        causes=self.serializer.causes_from_properties(
                            causes=_property_values(value=record.get("causes"), label="records")
                        ),
                    )
                    for record in row.records
                ],
            )
            for row in query.get_data()
        }

    async def list_validations(
        self, *, step_ids: Sequence[str], limit: int, offset: int, constraint_name: str | None = None
    ) -> dict[str, SchemaChangeValidationPage]:
        """Return one page of the validation records of each step, in the order of position, each with its causes.

        The records are returned without their failing nodes.

        Args:
            constraint_name: When given, the page and the count hold only the records of this constraint.

        """
        query = await SchemaChangeStepValidationPageQuery.init(
            db=self.db, parent_ids=step_ids, limit=limit, offset=offset, constraint_name=constraint_name
        )
        await query.execute(db=self.db)
        return self._validation_pages(query=query)

    async def list_parent_validations(
        self, *, parent_ids: Sequence[str], limit: int, offset: int
    ) -> dict[str, SchemaChangeValidationPage]:
        """Return one page of the validation records that hang from each application directly, in the order of position.

        Each record comes with its causes and without its failing nodes. A validation record of a step of an application is
        not one of them.
        """
        query = await SchemaChangeApplicationValidationPageQuery.init(
            db=self.db, parent_ids=parent_ids, limit=limit, offset=offset
        )
        await query.execute(db=self.db)
        return self._validation_pages(query=query)

    async def list_impact_validations(
        self, *, impact_ids: Sequence[str], limit: int, offset: int
    ) -> dict[str, SchemaChangeValidationPage]:
        """Return the validations of data changes for each impact in position order, without their failing nodes."""
        query = await SchemaChangeImpactValidationPageQuery.init(
            db=self.db, parent_ids=impact_ids, limit=limit, offset=offset
        )
        await query.execute(db=self.db)
        return self._validation_pages(query=query)

    def _validation_pages(self, query: RecordPageQuery) -> dict[str, SchemaChangeValidationPage]:
        return {
            row.parent_id: SchemaChangeValidationPage(
                count=row.count,
                validations=[
                    CausedValidation(
                        validation=self.serializer.validation_summary_from_properties(
                            properties=_properties(value=record.get("record"), label="records")
                        ),
                        causes=self.serializer.causes_from_properties(
                            causes=_property_values(value=record.get("causes"), label="records")
                        ),
                    )
                    for record in row.records
                ],
            )
            for row in query.get_data()
        }

    async def get_failing_nodes(self, *, validation_ids: Sequence[str]) -> dict[str, StoredFailingNodes]:
        """Return the total of failing nodes of each validation record, with the IDs and the details that it stores.

        Raises:
            ValueError: When a record does not store one detail for each ID.

        """
        query = SchemaChangeFailingNodesQuery(validation_ids=validation_ids)
        await query.execute(db=self.db)
        failing_nodes: dict[str, StoredFailingNodes] = {}
        for row in query.get_data():
            if len(row.node_ids) != len(row.details):
                raise ValueError(
                    f"The validation record {row.validation_id} stores {len(row.node_ids)} failing nodes "
                    f"and {len(row.details)} details"
                )
            failing_nodes[row.validation_id] = StoredFailingNodes(
                total=row.total, node_ids=row.node_ids, details=row.details
            )
        return failing_nodes

    async def list_operation_migrations(
        self, *, operations: Sequence[SchemaOperationKey], limit: int, offset: int
    ) -> dict[SchemaOperationKey, SchemaOperationMigrationPage]:
        """Return one page of the migration records that each operation caused, with one query for all of them.

        A page holds the records of the applications of the schema change, then the planned records of its impact.
        """
        positions: dict[str, set[int]] = {}
        for key in operations:
            positions.setdefault(key.schema_change_id, set()).add(key.position)
        query = SchemaOperationMigrationPageQuery(
            operation_positions={
                schema_change_id: sorted(schema_change_positions)
                for schema_change_id, schema_change_positions in positions.items()
            },
            limit=limit,
            offset=offset,
        )
        await query.execute(db=self.db)
        return {
            SchemaOperationKey(schema_change_id=row.schema_change_id, position=row.position): (
                SchemaOperationMigrationPage(
                    count=row.count,
                    links=[
                        self.serializer.migration_link_from_properties(
                            link_properties=stored.link, migration_properties=stored.migration, causes=stored.causes
                        )
                        for stored in row.links
                    ],
                )
            )
            for row in query.get_data()
        }

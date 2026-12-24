from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeStatus
from infrahub.core.schema_change.queries.properties import record_properties, record_property_list

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence

    from infrahub.core.query import CypherValue
    from infrahub.database import InfrahubDatabase


@dataclass(frozen=True)
class AppliedBranchVersion:
    branch: str
    version: int | None


class SchemaChangeAppliedVersionsQuery(Query):
    """Read each branch's latest applied version without loading changes or operations."""

    name = "schema-change-applied-versions"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, *, branches: Sequence[str]) -> None:
        super().__init__()
        self.params = {"branches": list(branches), "applied_status": SchemaChangeStatus.APPLIED.value}
        self.add_to_query(
            query="""
            UNWIND $branches AS branch_name
            OPTIONAL MATCH (change:%(schema_change_label)s {branch: branch_name, status: $applied_status})
            RETURN branch_name, max(change.version) AS version
            """
            % CYPHER_NAMES
        )
        self.return_labels = ["branch_name", "version"]

    def get_data(self) -> Generator[AppliedBranchVersion]:
        for row in self.get_results():
            yield AppliedBranchVersion(
                branch=row.get_as_type(label="branch_name", return_type=str),
                version=row.get_as_optional_type(label="version", return_type=int),
            )


@dataclass(frozen=True)
class SchemaChangeVersionQueryResult:
    schema_change_id: str
    version: int


class SchemaChangeHighestVersionQuery(Query):
    """Return the applied schema change with the highest version on a branch."""

    name = "schema-change-highest-version"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.limit = 1
        self.params["branch_name"] = branch_name
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $applied_status})
        RETURN schema_change.uuid AS schema_change_id, schema_change.version AS version
        ORDER BY schema_change.version DESC, schema_change.uuid
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "version"]

    def get_data(self) -> SchemaChangeVersionQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeVersionQueryResult(
            schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
            version=result.get_as_type(label="version", return_type=int),
        )


class SchemaChangeHighestVersionAtQuery(Query):
    """Return the applied schema change with the highest version on a branch, among those applied at or before a time."""

    name = "schema-change-highest-version-at"
    type = QueryType.READ
    insert_return = False

    def __init__(self, branch_name: str, applied_at_or_before: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.limit = 1
        self.params["branch_name"] = branch_name
        self.params["applied_at_or_before"] = applied_at_or_before
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:  # noqa: ARG002
        query = (
            """
        MATCH (schema_change:%(schema_change_label)s {branch: $branch_name, status: $applied_status})
        WHERE schema_change.applied_at <= $applied_at_or_before
        RETURN schema_change.uuid AS schema_change_id, schema_change.version AS version
        ORDER BY schema_change.version DESC, schema_change.uuid
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["schema_change_id", "version"]

    def get_data(self) -> SchemaChangeVersionQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return SchemaChangeVersionQueryResult(
            schema_change_id=result.get_as_type(label="schema_change_id", return_type=str),
            version=result.get_as_type(label="version", return_type=int),
        )


@dataclass(frozen=True)
class StoredSchemaChangeProperties:
    schema_change: Mapping[str, CypherValue]
    operations: tuple[Mapping[str, CypherValue], ...]


@dataclass(frozen=True)
class SchemaChangeAppliedListQueryResult:
    branch: str
    highest_version: int | None
    highest_version_at_or_before: int | None
    schema_changes: tuple[StoredSchemaChangeProperties, ...]


class SchemaChangeAppliedListQuery(Query):
    """Return, for each range of a branch and applied times, its applied schema changes with their operations.

    Each row also holds the highest applied version of the branch, which the range does not bound, and the highest one
    applied at or before the upper bound of the range, which its lower bound does not limit. Without an upper bound,
    the two are equal. A range gives one row even when the branch has no applied schema change. The schema changes come
    in no order, and the operations of each in the order of their position.
    """

    name = "schema-change-applied-list"
    type = QueryType.READ
    insert_return = False
    insert_limit = False

    def __init__(self, ranges: Sequence[Mapping[str, str | None]], **kwargs: Any) -> None:
        """Build the query.

        Args:
            ranges: Each range as its `branch`, and `applied_after` and `applied_at_or_before`, each a time or none.

        """
        super().__init__(**kwargs)
        self.params["ranges"] = [dict(applied_range) for applied_range in ranges]
        self.params["applied_status"] = SchemaChangeStatus.APPLIED.value
        query = (
            """
        UNWIND $ranges AS applied_range
        CALL (applied_range) {
            MATCH (schema_change:%(schema_change_label)s {branch: applied_range.branch, status: $applied_status})
            RETURN max(schema_change.version) AS highest_version,
                max(
                    CASE
                        WHEN applied_range.applied_at_or_before IS NULL
                            OR schema_change.applied_at <= applied_range.applied_at_or_before
                        THEN schema_change.version
                    END
                ) AS highest_version_at_or_before
        }
        CALL (applied_range) {
            MATCH (schema_change:%(schema_change_label)s {branch: applied_range.branch, status: $applied_status})
            WHERE (applied_range.applied_after IS NULL OR schema_change.applied_at > applied_range.applied_after)
                AND (
                    applied_range.applied_at_or_before IS NULL
                    OR schema_change.applied_at <= applied_range.applied_at_or_before
                )
            CALL (schema_change) {
                MATCH (schema_change)-[:%(has_operation)s]->(operation:%(operation_label)s)
                WITH operation
                ORDER BY operation.position
                RETURN collect(operation {.*}) AS operations
            }
            RETURN collect({schema_change: schema_change {.*}, operations: operations}) AS schema_changes
        }
        RETURN applied_range.branch AS branch, highest_version, highest_version_at_or_before, schema_changes
        """
            % CYPHER_NAMES
        )
        self.add_to_query(query)
        self.return_labels = ["branch", "highest_version", "highest_version_at_or_before", "schema_changes"]

    def get_data(self) -> Generator[SchemaChangeAppliedListQueryResult]:
        for result in self.get_results():
            yield SchemaChangeAppliedListQueryResult(
                branch=result.get_as_type(label="branch", return_type=str),
                highest_version=result.get_as_optional_type(label="highest_version", return_type=int),
                highest_version_at_or_before=result.get_as_optional_type(
                    label="highest_version_at_or_before", return_type=int
                ),
                schema_changes=tuple(
                    StoredSchemaChangeProperties(
                        schema_change=record_properties(value=row.get("schema_change"), label="schema_changes"),
                        operations=record_property_list(value=row.get("operations"), label="schema_changes"),
                    )
                    for row in record_property_list(value=result.get(label="schema_changes"), label="schema_changes")
                ),
            )

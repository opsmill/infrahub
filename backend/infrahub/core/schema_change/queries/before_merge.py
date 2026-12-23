from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.query import Query, QueryType
from infrahub.core.schema_change.constants import (
    BEFORE_MERGE_CALCULATION_BRANCH_STATUSES,
    SCHEMA_CHANGE_IMPACT_UNFINISHED_STATUSES,
)
from infrahub.core.schema_change.cypher_names import CYPHER_NAMES
from infrahub.core.schema_change.enums import SchemaChangeImpactType
from infrahub.core.schema_change.queries.impact import (
    SchemaChangeImpactFailQuery,
    SchemaChangeImpactStageQuery,
    SchemaChangeImpactTaskQuery,
    SchemaChangeImpactUpdateQueryResult,
    write_impact_steps,
)
from infrahub.core.schema_change.queries.properties import record_properties

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.core.query import CypherValue
    from infrahub.core.schema_change.record_serializer import ImpactStepParameter, RecordProperties


# A missing source would silently drop a planned step and its validations from a completed result.
_MATCH_STEPS = (
    """
    CALL () {
        UNWIND $steps AS planned
        MATCH (source:%(schema_change_label)s {uuid: planned.properties.source_schema_change_id})
        WITH collect({source: source, planned: planned}) AS found
        WHERE size(found) = size($steps)
        RETURN found
    }
"""
    % CYPHER_NAMES
)

_REPLACE_IMPACT = (
    """
    CALL (branch) {
        MATCH (previous:%(impact_label)s {branch: branch.name, impact_type: $impact_type})
        SET previous._write_lock = true
        REMOVE previous._write_lock
        WITH previous
        CALL (previous) {
            MATCH (previous)-[:%(impact_has_validation)s]->(data_validation:%(validation_label)s)
            DETACH DELETE data_validation
        }
        CALL (previous) {
            MATCH (previous)-[:%(impact_has_step)s]->(step:%(step_label)s)
            CALL (step) {
                MATCH (step)-[:%(step_has_migration)s|%(step_has_validation)s]->(record)
                DETACH DELETE record
            }
            DETACH DELETE step
        }
        DETACH DELETE previous
    }
    CREATE (impact:%(impact_label)s $impact)
"""
    % CYPHER_NAMES
)

_WRITE_DATA_VALIDATIONS = (
    """
    CALL (impact) {
        UNWIND $data_validations AS validation
        CREATE (record:%(validation_label)s)
        SET record = validation
        CREATE (impact)-[:%(impact_has_validation)s]->(record)
    }
"""
    % CYPHER_NAMES
)


@dataclass(frozen=True)
class BeforeMergeReplaceQueryResult:
    impact_id: str


class _BeforeMergeWriteQuery(Query):
    type = QueryType.WRITE
    insert_return = False

    def __init__(self, *, branch_name: str) -> None:
        super().__init__()
        self.params["impact_type"] = SchemaChangeImpactType.BEFORE_MERGE.value
        self.return_labels = ["impact_id"]
        self.params["branch_name"] = branch_name
        self.params["deleting_status"] = BranchStatus.DELETING.value
        # Deletion removes children in batches, so no writer may add records once deletion starts.
        self.add_to_query(
            """
            MATCH (branch:Branch {name: $branch_name})
            SET branch._write_lock = true
            REMOVE branch._write_lock
            WITH branch
            WHERE branch.status <> $deleting_status
            """
        )


class _BeforeMergeReplaceQuery(_BeforeMergeWriteQuery):
    def __init__(self, *, branch_name: str, impact: RecordProperties) -> None:
        super().__init__(branch_name=branch_name)
        self.params["impact"] = impact

    def get_data(self) -> BeforeMergeReplaceQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return BeforeMergeReplaceQueryResult(impact_id=result.get_as_type(label="impact_id", return_type=str))


class BeforeMergeStartQuery(_BeforeMergeReplaceQuery):
    name = "schema-change-before-merge-start"

    def __init__(self, *, branch_name: str, impact: RecordProperties, expected_impact_id: str | None) -> None:
        super().__init__(branch_name=branch_name, impact=impact)
        self.params["allowed_statuses"] = [status.value for status in BEFORE_MERGE_CALCULATION_BRANCH_STATUSES]
        self.params["expected_impact_id"] = expected_impact_id
        self.add_to_query(
            """
            AND branch.status IN $allowed_statuses
            OPTIONAL MATCH (current:%(impact_label)s {branch: branch.name, impact_type: $impact_type})
            WITH branch, current
            WHERE current.uuid = $expected_impact_id OR (current IS NULL AND $expected_impact_id IS NULL)
            WITH branch
            """
            % CYPHER_NAMES
        )
        self.add_to_query(_REPLACE_IMPACT)
        self.add_to_query("RETURN impact.uuid AS impact_id")


class BeforeMergeStoreDoneQuery(_BeforeMergeReplaceQuery):
    name = "schema-change-before-merge-store-done"

    def __init__(
        self,
        *,
        branch_name: str,
        impact: RecordProperties,
        steps: list[ImpactStepParameter],
        data_validations: list[RecordProperties],
    ) -> None:
        super().__init__(branch_name=branch_name, impact=impact)
        self.params["steps"] = steps
        self.params["data_validations"] = data_validations
        self.add_to_query(_MATCH_STEPS)
        self.add_to_query(_REPLACE_IMPACT)
        self.add_to_query("WITH impact, found")
        self.add_to_query(write_impact_steps())
        self.add_to_query(_WRITE_DATA_VALIDATIONS)
        self.add_to_query("RETURN impact.uuid AS impact_id")


class BeforeMergeSetTaskQuery(SchemaChangeImpactTaskQuery):
    name = "schema-change-before-merge-set-task"
    impact_type = SchemaChangeImpactType.BEFORE_MERGE


class BeforeMergeSetStageQuery(SchemaChangeImpactStageQuery):
    name = "schema-change-before-merge-set-stage"
    impact_type = SchemaChangeImpactType.BEFORE_MERGE


class BeforeMergeFailQuery(SchemaChangeImpactFailQuery):
    name = "schema-change-before-merge-fail"
    impact_type = SchemaChangeImpactType.BEFORE_MERGE


class BeforeMergeCompleteQuery(_BeforeMergeWriteQuery):
    name = "schema-change-before-merge-complete"

    def __init__(
        self,
        *,
        branch_name: str,
        impact_id: str,
        impact: RecordProperties,
        steps: list[ImpactStepParameter],
        data_validations: list[RecordProperties],
    ) -> None:
        super().__init__(branch_name=branch_name)
        self.params["impact_id"] = impact_id
        self.params["unfinished_statuses"] = [status.value for status in SCHEMA_CHANGE_IMPACT_UNFINISHED_STATUSES]
        self.params["impact"] = impact
        self.params["steps"] = steps
        self.params["data_validations"] = data_validations
        self.add_to_query(
            """
            MATCH (impact:%(impact_label)s {uuid: $impact_id, impact_type: $impact_type, branch: $branch_name})
            SET impact._write_lock = true
            REMOVE impact._write_lock
            WITH impact
            WHERE impact.status IN $unfinished_statuses
            """
            % CYPHER_NAMES
        )
        self.add_to_query(_MATCH_STEPS)
        self.add_to_query(
            """
            SET impact += $impact
            REMOVE impact.stage
            WITH impact, found
            """
        )
        self.add_to_query(write_impact_steps())
        self.add_to_query(_WRITE_DATA_VALIDATIONS)
        self.add_to_query("RETURN impact.uuid AS impact_id")

    def get_data(self) -> SchemaChangeImpactUpdateQueryResult:
        return SchemaChangeImpactUpdateQueryResult(written=self.get_result() is not None)


@dataclass(frozen=True)
class BeforeMergeGetQueryResult:
    impact: Mapping[str, CypherValue]


class BeforeMergeGetQuery(Query):
    name = "schema-change-before-merge-get"
    type = QueryType.READ
    insert_return = False

    def __init__(self, *, branch_name: str) -> None:
        super().__init__()
        self.params["branch_name"] = branch_name
        self.params["impact_type"] = SchemaChangeImpactType.BEFORE_MERGE.value
        self.add_to_query(
            """
            MATCH (impact:%(impact_label)s {branch: $branch_name, impact_type: $impact_type})
            RETURN impact {.*} AS impact
            """
            % CYPHER_NAMES
        )
        self.return_labels = ["impact"]

    def get_data(self) -> BeforeMergeGetQueryResult | None:
        result = self.get_result()
        if result is None:
            return None
        return BeforeMergeGetQueryResult(impact=record_properties(value=result.get(label="impact"), label="impact"))

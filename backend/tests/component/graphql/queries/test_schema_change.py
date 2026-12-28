from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

import pytest

from infrahub import config
from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID, PermissionDecision, SchemaPathType
from infrahub.core.initialization import create_branch
from infrahub.core.migrations.query.node_duplicate import NodeDuplicateQuery, SchemaNodeInfo
from infrahub.core.migrations.query.selection import MigrationKindCount
from infrahub.core.path import SchemaPath
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT
from infrahub.core.schema_change.enums import (
    SchemaChangeApplicationStatus,
    SchemaChangeInvalidOperationReason,
    SchemaChangeMigrationCountUnknownReason,
    SchemaChangeMigrationStatus,
    SchemaChangeStatus,
    SchemaChangeStepDirection,
    SchemaChangeStepStatus,
    SchemaChangeValidationResult,
    SchemaOperationType,
)
from infrahub.core.schema_change.factory import (
    build_merge_application_repository,
    build_rebase_application_repository,
    build_schema_change_history_reader,
    build_schema_change_impact_repository,
    build_schema_change_repository,
)
from infrahub.core.schema_change.history_reader import (
    SchemaOperationMigrationPageQuery,
)
from infrahub.core.schema_change.impact.impact_builder import (
    BuiltImpact,
    BuiltImpactStep,
    ImpactCalculationFacts,
    PlannedMigration,
)
from infrahub.core.schema_change.models import StagedOperationProblem
from infrahub.core.schema_change.operations import SchemaOperation
from infrahub.core.schema_change.replay.validation_runner import ValidationOutcome
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import AuthorizationError, BranchNotFoundError
from infrahub.graphql.initialization import prepare_graphql_params
from tests.component.core.merge.helpers import delete_branch
from tests.component.core.schema_change.failing_node_helpers import create_named_node, create_viewer
from tests.component.core.schema_change.helpers import (
    STAGING_USER_ID,
    StepSeed,
    ValidationRecordSeed,
    build_built_impact,
    build_direct_planned_step,
    seed_application_with_steps,
    store_applied_rebase,
    store_applied_schema_change,
)
from tests.helpers.branch_rebase import rebase_branch_graph
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql
from tests.helpers.schema import load_schema
from tests.helpers.schema.tag import TAG
from tests.helpers.schema_change import (
    SEEDED_FAILURE_ERROR,
    SEEDED_SUMMARY,
    BranchHistorySeed,
    MigrationSeed,
    SeededSchemaChange,
    SeededSchemaChangeHistory,
    attribute_migration,
    build_seeded_operations,
    derived_cause,
    seed_schema_change_history,
    stated_cause,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from graphql import ExecutionResult

    from infrahub.core.models import SchemaItemCause
    from infrahub.core.schema import NodeSchema
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChange
    from infrahub.core.schema_change.replay.planner import PlannedStep
    from infrahub.core.schema_change.repository import StagedSchemaChange
    from infrahub.database import InfrahubDatabase

BRANCH_WITH_CHANGES = "schema-change-branch"
BRANCH_WITHOUT_CHANGE = "branch-without-schema-change"
MIGRATION_ERROR = "Unable to convert the value of 2 nodes"
NBR_OPERATIONS = 3
MAIN_SUMMARY = "testcar_color_update_and_2_more"
BRANCH_SUMMARY = "testcar_color_update"
DELETED_SCHEMA_CHANGE_ID = "18a2cd5b-9c1e-4f7a-8b2d-5e6f7a8b9c0d"
LEFT_OUT_OPERATIONS = (
    '[{"position": 0, "operation": {"operation_type": "element_property", "kind": "TestCar", '
    '"section": "attributes", "element_name": "color", "property_name": "label", "value": "Color 0", '
    '"previous_value": null}, "reason": "already_exists_on_default_branch"}, '
    '{"position": 2, "operation": {"operation_type": "element_remove", "kind": "TestCar", '
    '"section": "attributes", "element_name": "color"}, "reason": "already_removed_on_default_branch"}]'
)
"""What the skipped step of the seeded merge stores: one operation with a value and one without."""
NBR_BRANCH_MIGRATIONS = SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT + 1
"""The migration records of each schema change of the branch, all caused by its only operation."""

SCHEMA_CHANGES_QUERY = """
query($limit: Int, $offset: Int, $status: [SchemaChangeStatus!]) {
  InfrahubSchemaChange(limit: $limit, offset: $offset, status: $status) {
    count
    edges {
      node {
        id
        name
        summary
        version
        status
        source
        branch
        created_at
        updated_at
        applied_at
        parent { id name version branch }
      }
    }
  }
}
"""

SCHEMA_CHANGES_BY_ID_QUERY = """
query($ids: [String!]) {
  InfrahubSchemaChange(ids: $ids) {
    count
    edges { node { id } }
  }
}
"""

SCHEMA_CHANGE_COUNT_BY_ID_QUERY = """
query($ids: [String!]) {
  InfrahubSchemaChange(ids: $ids) {
    count
  }
}
"""

OPERATIONS_QUERY = """
query($operations_limit: Int, $operations_offset: Int) {
  InfrahubSchemaChange(limit: 1, offset: 0) {
    edges {
      node {
        id
        operations(limit: $operations_limit, offset: $operations_offset) {
          count
          edges {
            node {
              position
              operation_type
              kind
              node_type
              section
              element_name
              property_name
              value
              previous_value
            }
          }
        }
      }
    }
  }
}
"""

STEPS_QUERY = """
query(
  $limit: Int
  $steps_limit: Int
  $steps_offset: Int
  $application_steps_limit: Int
  $application_steps_offset: Int
  $migrations_limit: Int
  $migrations_offset: Int
) {
  InfrahubSchemaChange(limit: $limit) {
    edges {
      node {
        id
        steps(limit: $steps_limit, offset: $steps_offset) {
          count
          edges {
            node {
              id
              position
              direction
              status
              at
              summary
              schema_change { id name version branch status }
              application {
                id
                type
                status
                target_branch
                source_branch
                branched_from
                at
                error
                created_at
                updated_at
                steps(limit: $application_steps_limit, offset: $application_steps_offset) {
                  count
                  edges { node { id position status } }
                }
              }
              migrations(limit: $migrations_limit, offset: $migrations_offset) {
                count
                edges {
                  node {
                    id
                    position
                    migration_name
                    path
                    path_type
                    schema_kind
                    field_name
                    property_name
                    status
                    errors
                    updated_at
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

STEP_DETAILS_QUERY = """
query {
  InfrahubSchemaChange {
    edges {
      node {
        steps {
          edges {
            node {
              application {
                id
                steps {
                  edges {
                    node {
                      position
                      error
                      left_out_operations {
                        reason
                        operation {
                          position
                          operation_type
                          kind
                          node_type
                          section
                          element_name
                          property_name
                          value
                          previous_value
                          migrations { count edges { cause node { id } } }
                        }
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

APPLICATION_MIGRATIONS_QUERY = """
query {
  InfrahubSchemaChange(limit: 1) {
    edges { node { steps { edges { node { application { migrations { count } } } } } } }
  }
}
"""

OPERATION_MIGRATIONS_QUERY = """
query($limit: Int, $operations_limit: Int, $migrations_limit: Int, $migrations_offset: Int) {
  InfrahubSchemaChange(limit: $limit, offset: 0) {
    edges {
      node {
        id
        operations(limit: $operations_limit) {
          edges {
            node {
              position
              migrations(limit: $migrations_limit, offset: $migrations_offset) {
                count
                edges {
                  cause
                  node {
                    id
                    position
                    migration_name
                    path
                    path_type
                    schema_kind
                    field_name
                    property_name
                    status
                    errors
                    causes { position cause }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

OPERATION_MIGRATIONS_TWO_PAGES_QUERY = """
query {
  InfrahubSchemaChange(limit: 1, offset: 0) {
    edges {
      node {
        id
        operations(limit: 1) {
          edges {
            node {
              first_page: migrations(limit: 2) { count edges { node { position } } }
              second_page: migrations(limit: 2, offset: 2) { count edges { node { position } } }
            }
          }
        }
      }
    }
  }
}
"""

OPERATION_MIGRATION_COUNT_QUERY = """
query {
  InfrahubSchemaChange(offset: 0) {
    edges { node { id operations { edges { node { position migrations { count } } } } } }
  }
}
"""

NESTED_FIELDS_QUERY = """
query($limit: Int) {
  InfrahubSchemaChange(limit: $limit, offset: 0) {
    count
    edges {
      node {
        name
        parent { name }
        operations(limit: 2) { count edges { node { position value } } }
        steps(limit: 2) {
          count
          edges {
            node {
              status
              application { status steps(limit: 1) { count edges { node { status } } } }
              migrations(limit: 1) { count edges { node { status errors } } }
            }
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class RefusedPageCase:
    name: str
    query: str
    variables: dict[str, Any]
    expected_error: str


REFUSED_PAGE_CASES: list[RefusedPageCase] = [
    RefusedPageCase(
        name="limit_below_1", query=SCHEMA_CHANGES_QUERY, variables={"limit": 0}, expected_error="limit must be >= 1"
    ),
    RefusedPageCase(
        name="limit_above_maximum",
        query=SCHEMA_CHANGES_QUERY,
        variables={"limit": 51},
        expected_error="limit must be <= 50",
    ),
    RefusedPageCase(
        name="offset_below_0",
        query=SCHEMA_CHANGES_QUERY,
        variables={"offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="operations_limit_below_1",
        query=OPERATIONS_QUERY,
        variables={"operations_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="operations_limit_above_maximum",
        query=OPERATIONS_QUERY,
        variables={"operations_limit": 501},
        expected_error="limit must be <= 500",
    ),
    RefusedPageCase(
        name="operations_offset_below_0",
        query=OPERATIONS_QUERY,
        variables={"operations_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="steps_limit_below_1",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="steps_limit_above_maximum",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 51},
        expected_error="limit must be <= 50",
    ),
    RefusedPageCase(
        name="steps_offset_below_0",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="application_steps_limit_below_1",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 1, "application_steps_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="application_steps_limit_above_maximum",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 1, "application_steps_limit": 51},
        expected_error="limit must be <= 50",
    ),
    RefusedPageCase(
        name="application_steps_offset_below_0",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 1, "application_steps_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="migrations_limit_below_1",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 1, "migrations_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="migrations_limit_above_maximum",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 1, "migrations_limit": 501},
        expected_error="limit must be <= 500",
    ),
    RefusedPageCase(
        name="migrations_offset_below_0",
        query=STEPS_QUERY,
        variables={"limit": 1, "steps_limit": 1, "migrations_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="operation_migrations_limit_below_1",
        query=OPERATION_MIGRATIONS_QUERY,
        variables={"limit": 1, "operations_limit": 1, "migrations_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="operation_migrations_limit_above_maximum",
        query=OPERATION_MIGRATIONS_QUERY,
        variables={"limit": 1, "operations_limit": 1, "migrations_limit": 501},
        expected_error="limit must be <= 500",
    ),
    RefusedPageCase(
        name="operation_migrations_offset_below_0",
        query=OPERATION_MIGRATIONS_QUERY,
        variables={"limit": 1, "operations_limit": 1, "migrations_offset": -1},
        expected_error="offset must be >= 0",
    ),
]


@dataclass(frozen=True)
class OperationMigrationPageCase:
    name: str
    variables: dict[str, Any]
    expected_positions: list[int]
    """The positions of the migration records on the page of the only operation of the schema change."""


OPERATION_MIGRATION_PAGE_CASES: list[OperationMigrationPageCase] = [
    OperationMigrationPageCase(
        name="default_limit",
        variables={},
        expected_positions=list(range(SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT)),
    ),
    OperationMigrationPageCase(
        name="page_after_the_first",
        variables={"migrations_offset": SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT},
        expected_positions=[SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT],
    ),
    OperationMigrationPageCase(
        name="limit_and_offset", variables={"migrations_limit": 3, "migrations_offset": 2}, expected_positions=[2, 3, 4]
    ),
]


@dataclass(frozen=True)
class NestedPageCase:
    name: str
    variables: dict[str, Any]
    expected: dict[str, tuple[int, list[tuple[str, int, list[int]]]]]
    """For each schema change of main, its number of steps and, for each step on the page, the name of its
    application, its number of migration records and the positions of the migration records on the page."""


NESTED_PAGE_CASES: list[NestedPageCase] = [
    NestedPageCase(
        name="second_step_of_each_schema_change",
        variables={"steps_limit": 1, "steps_offset": 1},
        expected={"applied_1": (2, [("merge", 0, [])]), "failed": (1, []), "applied_2": (1, [])},
    ),
    NestedPageCase(
        name="steps_past_the_end",
        variables={"steps_offset": 3},
        expected={"applied_1": (2, []), "failed": (1, []), "applied_2": (1, [])},
    ),
    NestedPageCase(
        name="second_migration_record_of_each_first_step",
        variables={"steps_limit": 1, "migrations_limit": 1, "migrations_offset": 1},
        expected={
            "applied_1": (2, [("applied_1", 2, [1])]),
            "failed": (1, [("failed", 2, [1])]),
            "applied_2": (1, [("applied_2", 2, [1])]),
        },
    ),
    NestedPageCase(
        name="migration_records_past_the_end",
        variables={"steps_limit": 2, "migrations_offset": 2},
        expected={
            "applied_1": (2, [("applied_1", 2, []), ("merge", 0, [])]),
            "failed": (1, [("failed", 2, [])]),
            "applied_2": (1, [("applied_2", 2, [])]),
        },
    ),
]


@dataclass(frozen=True)
class LaterApplication:
    id: str
    at: Timestamp
    step_ids: list[str]
    """In the order of the position of the steps."""


@dataclass(frozen=True)
class SeededQueryHistory:
    branches: dict[str, Branch]
    history: SeededSchemaChangeHistory
    later_merge: LaterApplication
    """The merge of the branch with changes, which holds a step of the first schema change of main.

    Its second step is skipped and has no schema change.
    """


@pytest.fixture(scope="class")
async def seeded_query_history(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
    session_admin_scope_class: AccountSession,
) -> SeededQueryHistory:
    branch_with_changes = await create_branch(branch_name=BRANCH_WITH_CHANGES, db=db)
    branch_without_change = await create_branch(branch_name=BRANCH_WITHOUT_CHANGE, db=db)
    main_history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=default_branch_scope_class.name,
                changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.FAILED, SchemaChangeStatus.APPLIED],
                nbr_operations=NBR_OPERATIONS,
                migrations=[
                    MigrationSeed(
                        migration=attribute_migration(causes=[stated_cause(position=0)]),
                        status=SchemaChangeMigrationStatus.APPLIED,
                        nbr_migrations_executed=0,
                    ),
                    MigrationSeed(
                        migration=attribute_migration(
                            migration_name="attribute.kind.update",
                            field_name="name",
                            causes=[derived_cause(position=0), stated_cause(position=1)],
                        ),
                        status=SchemaChangeMigrationStatus.FAILED,
                        nbr_migrations_executed=1,
                        errors=(MIGRATION_ERROR,),
                    ),
                ],
            )
        ],
    )
    branch_history = await seed_schema_change_history(
        db=db,
        branches=[
            BranchHistorySeed(
                branch=BRANCH_WITH_CHANGES,
                changes=[SchemaChangeStatus.APPLIED, SchemaChangeStatus.APPLIED],
                first_version=3,
                first_parent_id=main_history.applied_on_branch(default_branch_scope_class.name)[-1].id,
                migrations=[
                    MigrationSeed(
                        migration=attribute_migration(field_name=f"field_{index}", causes=[stated_cause(position=0)])
                    )
                    for index in range(NBR_BRANCH_MIGRATIONS)
                ],
            )
        ],
    )
    first_main_change = main_history.on_branch(default_branch_scope_class.name)[0]
    merge_at = first_main_change.at.add(minutes=1)
    merge = await seed_application_with_steps(
        db=db,
        branch=default_branch_scope_class.name,
        application_type="merge",
        status="applied",
        at=merge_at,
        source_branch=BRANCH_WITH_CHANGES,
        steps=[
            StepSeed(
                direction="default_on_branch",
                status="applied",
                schema_change_id=first_main_change.id,
                at=merge_at,
                summary=MAIN_SUMMARY,
            ),
            StepSeed(
                direction="branch_on_default",
                status="skipped",
                schema_change_id=None,
                source_schema_change_id=DELETED_SCHEMA_CHANGE_ID,
                summary=BRANCH_SUMMARY,
                left_out_operations=LEFT_OUT_OPERATIONS,
            ),
        ],
    )
    return SeededQueryHistory(
        later_merge=LaterApplication(id=merge.id, at=merge_at, step_ids=[step.id for step in merge.steps]),
        branches={
            default_branch_scope_class.name: default_branch_scope_class,
            BRANCH_WITH_CHANGES: branch_with_changes,
            BRANCH_WITHOUT_CHANGE: branch_without_change,
        },
        history=SeededSchemaChangeHistory(schema_changes=main_history.schema_changes + branch_history.schema_changes),
    )


class TestSchemaChangeHistoryQuery:
    async def _run_query(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        account_session: AccountSession,
        query: str,
        variables: dict[str, Any] | None = None,
    ) -> ExecutionResult:
        gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=account_session)
        return await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values=variables or {},
        )

    async def _query_data(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        account_session: AccountSession,
        query: str,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        result = await self._run_query(
            db=db, branch=branch, account_session=account_session, query=query, variables=variables
        )
        assert result.errors is None, f"GraphQL errors: {result.errors}"
        assert result.data
        return result.data["InfrahubSchemaChange"]

    async def test_query_returns_the_schema_changes_of_the_branch_of_the_request_only(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        history = seeded_query_history.history

        main_data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
        )
        branch_data = await self._query_data(
            db=db,
            branch=seeded_query_history.branches[BRANCH_WITH_CHANGES],
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
        )

        applied_1, failed, applied_2 = history.on_branch(default_branch_scope_class.name)
        assert main_data["count"] == 3
        assert [(edge["node"]["id"], edge["node"]["branch"]) for edge in main_data["edges"]] == [
            (applied_2.id, default_branch_scope_class.name),
            (failed.id, default_branch_scope_class.name),
            (applied_1.id, default_branch_scope_class.name),
        ]
        branch_change_3, branch_change_4 = history.on_branch(BRANCH_WITH_CHANGES)
        assert branch_data["count"] == 2
        assert [(edge["node"]["id"], edge["node"]["branch"]) for edge in branch_data["edges"]] == [
            (branch_change_4.id, BRANCH_WITH_CHANGES),
            (branch_change_3.id, BRANCH_WITH_CHANGES),
        ]

    async def test_count_and_edges_follow_limit_and_offset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)

        first_page = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
            variables={"limit": 2, "offset": 0},
        )
        second_page = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
            variables={"limit": 2, "offset": 2},
        )
        failed_only = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
            variables={"status": ["FAILED"]},
        )
        no_status = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
            variables={"status": []},
        )

        assert (first_page["count"], [edge["node"]["id"] for edge in first_page["edges"]]) == (
            3,
            [applied_2.id, failed.id],
        )
        assert (second_page["count"], [edge["node"]["id"] for edge in second_page["edges"]]) == (3, [applied_1.id])
        assert (failed_only["count"], [edge["node"]["id"] for edge in failed_only["edges"]]) == (1, [failed.id])
        assert (no_status["count"], no_status["edges"]) == (0, [])

    async def test_ids_filter_returns_the_schema_changes_with_those_ids_and_their_count(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, _, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)

        by_id = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_BY_ID_QUERY,
            variables={"ids": [applied_1.id, applied_2.id]},
        )
        count_only = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGE_COUNT_BY_ID_QUERY,
            variables={"ids": [applied_1.id, applied_2.id]},
        )

        assert (by_id["count"], [edge["node"]["id"] for edge in by_id["edges"]]) == (2, [applied_2.id, applied_1.id])
        assert count_only == {"count": 2}

    async def test_schema_change_fields_have_the_values_of_the_contract(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        history = seeded_query_history.history
        applied_1, failed, applied_2 = history.on_branch(default_branch_scope_class.name)
        branch_change_3, branch_change_4 = history.on_branch(BRANCH_WITH_CHANGES)

        main_data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
        )
        branch_data = await self._query_data(
            db=db,
            branch=seeded_query_history.branches[BRANCH_WITH_CHANGES],
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
        )

        nodes = [edge["node"] for edge in [*reversed(main_data["edges"]), *reversed(branch_data["edges"])]]
        assert [
            {key: value for key, value in node.items() if key not in {"created_at", "updated_at", "applied_at"}}
            for node in nodes
        ] == [
            {
                "id": applied_1.id,
                "name": f"00001_{MAIN_SUMMARY}",
                "summary": MAIN_SUMMARY,
                "version": 1,
                "status": "APPLIED",
                "source": "USER",
                "branch": "main",
                "parent": None,
            },
            {
                "id": failed.id,
                "name": MAIN_SUMMARY,
                "summary": MAIN_SUMMARY,
                "version": None,
                "status": "FAILED",
                "source": "USER",
                "branch": "main",
                "parent": None,
            },
            {
                "id": applied_2.id,
                "name": f"00002_{MAIN_SUMMARY}",
                "summary": MAIN_SUMMARY,
                "version": 2,
                "status": "APPLIED",
                "source": "USER",
                "branch": "main",
                "parent": {"id": applied_1.id, "name": f"00001_{MAIN_SUMMARY}", "version": 1, "branch": "main"},
            },
            {
                "id": branch_change_3.id,
                "name": f"00003_{BRANCH_SUMMARY}",
                "summary": BRANCH_SUMMARY,
                "version": 3,
                "status": "APPLIED",
                "source": "USER",
                "branch": BRANCH_WITH_CHANGES,
                "parent": {"id": applied_2.id, "name": f"00002_{MAIN_SUMMARY}", "version": 2, "branch": "main"},
            },
            {
                "id": branch_change_4.id,
                "name": f"00004_{BRANCH_SUMMARY}",
                "summary": BRANCH_SUMMARY,
                "version": 4,
                "status": "APPLIED",
                "source": "USER",
                "branch": BRANCH_WITH_CHANGES,
                "parent": {
                    "id": branch_change_3.id,
                    "name": f"00003_{BRANCH_SUMMARY}",
                    "version": 3,
                    "branch": BRANCH_WITH_CHANGES,
                },
            },
        ]
        assert [Timestamp(node["applied_at"]) if node["applied_at"] else None for node in nodes] == [
            applied_1.at,
            None,
            applied_2.at,
            branch_change_3.at,
            branch_change_4.at,
        ]

        reader = build_schema_change_history_reader(db=db)
        stored: dict[str, SchemaChange] = {}
        for branch_name in (default_branch_scope_class.name, BRANCH_WITH_CHANGES):
            page = await reader.list_schema_changes(branch=branch_name, limit=10, offset=0)
            stored.update({str(entry.schema_change.uuid): entry.schema_change for entry in page.entries})
        assert len(stored) == len(nodes)
        assert [(Timestamp(node["created_at"]), Timestamp(node["updated_at"])) for node in nodes] == [
            (Timestamp(stored[node["id"]].created_at), Timestamp(stored[node["id"]].updated_at)) for node in nodes
        ]

    async def test_operations_come_in_pages_in_the_order_of_position_with_the_count(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        latest_change = seeded_query_history.history.on_branch(default_branch_scope_class.name)[-1]

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=OPERATIONS_QUERY,
            variables={"operations_limit": 2, "operations_offset": 1},
        )

        (edge,) = data["edges"]
        assert edge["node"]["id"] == latest_change.id
        operations = edge["node"]["operations"]
        assert operations["count"] == NBR_OPERATIONS
        assert [operation["node"] for operation in operations["edges"]] == [
            {
                "position": position,
                "operation_type": "ELEMENT_PROPERTY",
                "kind": "TestCar",
                "node_type": None,
                "section": "ATTRIBUTES",
                "element_name": "color",
                "property_name": "label",
                "value": f"Color {position}",
                "previous_value": f"Color {position - 1}",
            }
            for position in (1, 2)
        ]

    async def test_steps_of_a_schema_change_their_application_and_their_migration_records_have_the_values_of_the_contract(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)
        merge = seeded_query_history.later_merge

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=STEPS_QUERY,
        )

        def timestamp(value: str | None) -> Timestamp | None:
            return Timestamp(value) if value is not None else None

        def describe_application(application: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": application["id"],
                "type": application["type"],
                "status": application["status"],
                "target_branch": application["target_branch"],
                "source_branch": application["source_branch"],
                "branched_from": timestamp(application["branched_from"]),
                "at": Timestamp(application["at"]),
                "error": application["error"],
                "steps": {
                    "count": application["steps"]["count"],
                    "edges": [
                        (edge["node"]["position"], edge["node"]["status"]) for edge in application["steps"]["edges"]
                    ],
                },
            }

        def describe(step: dict[str, Any]) -> dict[str, Any]:
            return {
                "position": step["position"],
                "direction": step["direction"],
                "status": step["status"],
                "at": timestamp(step["at"]),
                "summary": step["summary"],
                "schema_change": step["schema_change"],
                "application": describe_application(step["application"]),
                "migrations": {
                    "count": step["migrations"]["count"],
                    "edges": [
                        {key: value for key, value in edge["node"].items() if key not in {"id", "updated_at"}}
                        for edge in step["migrations"]["edges"]
                    ],
                },
            }

        def migration(position: int, status: str) -> dict[str, Any]:
            first = position == 0
            return {
                "position": position,
                "migration_name": "node.attribute.add" if first else "attribute.kind.update",
                "path": "schema/TestCar/color" if first else "schema/TestCar/name",
                "path_type": "ATTRIBUTE",
                "schema_kind": "TestCar",
                "field_name": "color" if first else "name",
                "property_name": None,
                "status": status,
                "errors": [] if first else [MIGRATION_ERROR],
            }

        def load_step(
            schema_change: dict[str, Any],
            application_id: str,
            status: str,
            at: Timestamp,
            error: str | None,
            migrations: list[str],
        ) -> dict[str, Any]:
            return {
                "position": 0,
                "direction": "DIRECT",
                "status": status,
                "at": at,
                "summary": MAIN_SUMMARY,
                "schema_change": schema_change,
                "application": {
                    "id": application_id,
                    "type": "LOAD",
                    "status": status,
                    "target_branch": "main",
                    "source_branch": None,
                    "branched_from": None,
                    "at": at,
                    "error": error,
                    "steps": {"count": 1, "edges": [(0, status)]},
                },
                "migrations": {
                    "count": len(migrations),
                    "edges": [
                        migration(position=position, status=migration_status)
                        for position, migration_status in enumerate(migrations)
                    ],
                },
            }

        first_schema_change = {
            "id": applied_1.id,
            "name": f"00001_{MAIN_SUMMARY}",
            "version": 1,
            "branch": "main",
            "status": "APPLIED",
        }

        assert {
            edge["node"]["id"]: {
                "count": edge["node"]["steps"]["count"],
                "edges": [describe(step["node"]) for step in edge["node"]["steps"]["edges"]],
            }
            for edge in data["edges"]
        } == {
            applied_1.id: {
                "count": 2,
                "edges": [
                    load_step(
                        schema_change=first_schema_change,
                        application_id=applied_1.application_id,
                        status="APPLIED",
                        at=applied_1.at,
                        error=None,
                        migrations=["APPLIED", "FAILED"],
                    ),
                    {
                        "position": 0,
                        "direction": "DEFAULT_ON_BRANCH",
                        "status": "APPLIED",
                        "at": merge.at,
                        "summary": MAIN_SUMMARY,
                        "schema_change": first_schema_change,
                        "application": {
                            "id": merge.id,
                            "type": "MERGE",
                            "status": "APPLIED",
                            "target_branch": "main",
                            "source_branch": BRANCH_WITH_CHANGES,
                            "branched_from": None,
                            "at": merge.at,
                            "error": None,
                            "steps": {"count": 2, "edges": [(0, "APPLIED"), (1, "SKIPPED")]},
                        },
                        "migrations": {"count": 0, "edges": []},
                    },
                ],
            },
            failed.id: {
                "count": 1,
                "edges": [
                    load_step(
                        schema_change={
                            "id": failed.id,
                            "name": MAIN_SUMMARY,
                            "version": None,
                            "branch": "main",
                            "status": "FAILED",
                        },
                        application_id=failed.application_id,
                        status="FAILED",
                        at=failed.at,
                        error=SEEDED_FAILURE_ERROR,
                        migrations=["ROLLED_BACK", "FAILED"],
                    )
                ],
            },
            applied_2.id: {
                "count": 1,
                "edges": [
                    load_step(
                        schema_change={
                            "id": applied_2.id,
                            "name": f"00002_{MAIN_SUMMARY}",
                            "version": 2,
                            "branch": "main",
                            "status": "APPLIED",
                        },
                        application_id=applied_2.application_id,
                        status="APPLIED",
                        at=applied_2.at,
                        error=None,
                        migrations=["APPLIED", "FAILED"],
                    )
                ],
            },
        }

    async def test_steps_of_an_application_come_in_pages_in_the_order_of_position_with_their_count(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1 = seeded_query_history.history.on_branch(default_branch_scope_class.name)[0]
        merge = seeded_query_history.later_merge

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=STEPS_QUERY,
            variables={"application_steps_limit": 1, "application_steps_offset": 1},
        )

        steps = {edge["node"]["id"]: edge["node"]["steps"]["edges"] for edge in data["edges"]}
        assert {
            step["node"]["application"]["id"]: (
                step["node"]["application"]["steps"]["count"],
                [
                    (application_step["node"]["id"], application_step["node"]["position"])
                    for application_step in step["node"]["application"]["steps"]["edges"]
                ],
            )
            for step in steps[applied_1.id]
        } == {
            applied_1.application_id: (1, []),
            merge.id: (2, [(merge.step_ids[1], 1)]),
        }

    async def test_steps_of_an_application_return_their_error_and_their_left_out_operations(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)
        merge = seeded_query_history.later_merge

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=STEP_DETAILS_QUERY,
        )

        def left_out_operation(position: int, operation_type: str, property_name: str | None, value: str | None) -> Any:
            return {
                "position": position,
                "operation_type": operation_type,
                "kind": "TestCar",
                "node_type": None,
                "section": "ATTRIBUTES",
                "element_name": "color",
                "property_name": property_name,
                "value": value,
                "previous_value": None,
                "migrations": {"count": 0, "edges": []},
            }

        assert {
            (schema_change_step["node"]["application"]["id"], step["node"]["position"]): (
                step["node"]["error"],
                step["node"]["left_out_operations"],
            )
            for edge in data["edges"]
            for schema_change_step in edge["node"]["steps"]["edges"]
            for step in schema_change_step["node"]["application"]["steps"]["edges"]
        } == {
            (applied_1.application_id, 0): (None, []),
            (merge.id, 0): (None, []),
            (
                merge.id,
                1,
            ): (
                None,
                [
                    {
                        "reason": "ALREADY_EXISTS_ON_DEFAULT_BRANCH",
                        "operation": left_out_operation(
                            position=0, operation_type="ELEMENT_PROPERTY", property_name="label", value="Color 0"
                        ),
                    },
                    {
                        "reason": "ALREADY_REMOVED_ON_DEFAULT_BRANCH",
                        "operation": left_out_operation(
                            position=2, operation_type="ELEMENT_REMOVE", property_name=None, value=None
                        ),
                    },
                ],
            ),
            (failed.application_id, 0): (SEEDED_FAILURE_ERROR, []),
            (applied_2.application_id, 0): (None, []),
        }

    async def test_migrations_are_not_a_field_of_an_application(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        result = await self._run_query(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=APPLICATION_MIGRATIONS_QUERY,
        )

        assert result.errors
        assert [error.message for error in result.errors] == [
            "Cannot query field 'migrations' on type 'InfrahubSchemaChangeApplication'."
        ]

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in NESTED_PAGE_CASES])
    async def test_steps_of_a_schema_change_and_migration_records_come_in_pages_with_their_count(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
        test_case: NestedPageCase,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)
        merge = seeded_query_history.later_merge
        application_ids = {
            "applied_1": applied_1.application_id,
            "merge": merge.id,
            "failed": failed.application_id,
            "applied_2": applied_2.application_id,
        }
        names = {application_id: name for name, application_id in application_ids.items()}

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=STEPS_QUERY,
            variables=test_case.variables,
        )

        assert {
            edge["node"]["id"]: (
                edge["node"]["steps"]["count"],
                [
                    (
                        names[step["node"]["application"]["id"]],
                        step["node"]["migrations"]["count"],
                        [migration["node"]["position"] for migration in step["node"]["migrations"]["edges"]],
                    )
                    for step in edge["node"]["steps"]["edges"]
                ],
            )
            for edge in data["edges"]
        } == {
            applied_1.id: test_case.expected["applied_1"],
            failed.id: test_case.expected["failed"],
            applied_2.id: test_case.expected["applied_2"],
        }

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in REFUSED_PAGE_CASES])
    async def test_out_of_range_limit_or_offset_is_refused(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
        test_case: RefusedPageCase,
    ) -> None:
        result = await self._run_query(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=test_case.query,
            variables=test_case.variables,
        )

        assert result.errors
        assert [error.message for error in result.errors] == [test_case.expected_error]

    async def test_branch_without_schema_change_returns_an_empty_page(
        self,
        db: InfrahubDatabase,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        data = await self._query_data(
            db=db,
            branch=seeded_query_history.branches[BRANCH_WITHOUT_CHANGE],
            account_session=session_admin_scope_class,
            query=SCHEMA_CHANGES_QUERY,
        )

        assert data == {"count": 0, "edges": []}

    async def test_history_reads_only_the_requested_counts_and_pages(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        summary = await self._query_data(
            db=counting_db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query="{ InfrahubSchemaChange { count } }",
        )
        assert summary == {"count": 3}
        assert counting_db.count_for("schema-change-count") == 1
        assert counting_db.count_for("schema-change-list") == 0

        counting_db.reset_counts()
        page = await self._query_data(
            db=counting_db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query="{ InfrahubSchemaChange(limit: 1) { edges { node { operations { count } } } } }",
        )
        assert page == {"edges": [{"node": {"operations": {"count": NBR_OPERATIONS}}}]}
        assert counting_db.count_for("schema-change-count") == 0
        assert counting_db.count_for("schema-change-list") == 1
        assert counting_db.count_for("schema-change-operation-page") == 1
        assert counting_db.items_for(name="schema-change-operation-page", column="records") == 0

    async def test_a_page_runs_the_same_number_of_queries_whatever_its_number_of_schema_changes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        async def count_queries(limit: int) -> tuple[int, int]:
            counting_db.reset_counts()
            data = await self._query_data(
                db=counting_db,
                branch=default_branch_scope_class,
                account_session=session_admin_scope_class,
                query=NESTED_FIELDS_QUERY,
                variables={"limit": limit},
            )
            return len(data["edges"]), sum(counting_db.query_counts.values())

        await count_queries(limit=1)
        nbr_edges_small_page, nbr_queries_small_page = await count_queries(limit=1)
        nbr_edges_full_page, nbr_queries_full_page = await count_queries(limit=3)

        assert (nbr_edges_small_page, nbr_edges_full_page) == (1, 3)
        assert nbr_queries_small_page > 0
        assert nbr_queries_full_page == nbr_queries_small_page

    async def test_migrations_of_each_operation_have_the_cause_on_the_edge_and_the_values_of_the_contract(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=OPERATION_MIGRATIONS_QUERY,
        )

        def describe(operations: dict[str, Any]) -> dict[int, dict[str, Any]]:
            return {
                operation["node"]["position"]: {
                    "count": operation["node"]["migrations"]["count"],
                    "edges": [
                        {
                            "cause": edge["cause"],
                            "node": {key: value for key, value in edge["node"].items() if key != "id"},
                        }
                        for edge in operation["node"]["migrations"]["edges"]
                    ],
                }
                for operation in operations["edges"]
            }

        def color_addition(status: str) -> dict[str, Any]:
            return {
                "position": 0,
                "migration_name": "node.attribute.add",
                "path": "schema/TestCar/color",
                "path_type": "ATTRIBUTE",
                "schema_kind": "TestCar",
                "field_name": "color",
                "property_name": None,
                "status": status,
                "errors": [],
                "causes": [{"position": 0, "cause": "STATED"}],
            }

        name_kind_update = {
            "position": 1,
            "migration_name": "attribute.kind.update",
            "path": "schema/TestCar/name",
            "path_type": "ATTRIBUTE",
            "schema_kind": "TestCar",
            "field_name": "name",
            "property_name": None,
            "status": "FAILED",
            "errors": [MIGRATION_ERROR],
            "causes": [{"position": 0, "cause": "DERIVED"}, {"position": 1, "cause": "STATED"}],
        }

        def operations(color_addition_status: str) -> dict[int, dict[str, Any]]:
            return {
                0: {
                    "count": 2,
                    "edges": [
                        {"cause": "STATED", "node": color_addition(status=color_addition_status)},
                        {"cause": "DERIVED", "node": name_kind_update},
                    ],
                },
                1: {"count": 1, "edges": [{"cause": "STATED", "node": name_kind_update}]},
                2: {"count": 0, "edges": []},
            }

        assert [len(edge["node"]["operations"]["edges"]) for edge in data["edges"]] == [
            NBR_OPERATIONS,
            NBR_OPERATIONS,
            NBR_OPERATIONS,
        ]
        assert {edge["node"]["id"]: describe(operations=edge["node"]["operations"]) for edge in data["edges"]} == {
            applied_1.id: operations(color_addition_status="APPLIED"),
            failed.id: operations(color_addition_status="ROLLED_BACK"),
            applied_2.id: operations(color_addition_status="APPLIED"),
        }
        for edge in data["edges"]:
            first_operation, second_operation, _ = edge["node"]["operations"]["edges"]
            assert (
                first_operation["node"]["migrations"]["edges"][1]["node"]["id"]
                == second_operation["node"]["migrations"]["edges"][0]["node"]["id"]
            )

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in OPERATION_MIGRATION_PAGE_CASES])
    async def test_migrations_of_an_operation_come_in_pages_with_their_count(
        self,
        db: InfrahubDatabase,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
        test_case: OperationMigrationPageCase,
    ) -> None:
        latest_branch_change = seeded_query_history.history.on_branch(BRANCH_WITH_CHANGES)[-1]

        data = await self._query_data(
            db=db,
            branch=seeded_query_history.branches[BRANCH_WITH_CHANGES],
            account_session=session_admin_scope_class,
            query=OPERATION_MIGRATIONS_QUERY,
            variables={"limit": 1, **test_case.variables},
        )

        (edge,) = data["edges"]
        (operation,) = edge["node"]["operations"]["edges"]
        migrations = operation["node"]["migrations"]
        assert (edge["node"]["id"], operation["node"]["position"]) == (latest_branch_change.id, 0)
        assert (
            migrations["count"],
            [(migration["cause"], migration["node"]["position"]) for migration in migrations["edges"]],
        ) == (NBR_BRANCH_MIGRATIONS, [("STATED", position) for position in test_case.expected_positions])

    async def test_two_pages_of_the_migrations_of_an_operation_in_one_request_each_get_their_own_records(
        self,
        db: InfrahubDatabase,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        latest_branch_change = seeded_query_history.history.on_branch(BRANCH_WITH_CHANGES)[-1]
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        data = await self._query_data(
            db=counting_db,
            branch=seeded_query_history.branches[BRANCH_WITH_CHANGES],
            account_session=session_admin_scope_class,
            query=OPERATION_MIGRATIONS_TWO_PAGES_QUERY,
        )

        (edge,) = data["edges"]
        (operation,) = edge["node"]["operations"]["edges"]
        assert edge["node"]["id"] == latest_branch_change.id
        assert {
            alias: (page["count"], [migration["node"]["position"] for migration in page["edges"]])
            for alias, page in operation["node"].items()
        } == {"first_page": (NBR_BRANCH_MIGRATIONS, [0, 1]), "second_page": (NBR_BRANCH_MIGRATIONS, [2, 3])}
        assert counting_db.count_for(name=SchemaOperationMigrationPageQuery.name) == 2

    async def test_the_migrations_of_every_operation_of_a_page_come_from_one_query_whatever_the_fields_selected(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        edges_data = await self._query_data(
            db=counting_db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=OPERATION_MIGRATIONS_QUERY,
        )
        nbr_page_queries_with_edges = counting_db.count_for(name=SchemaOperationMigrationPageQuery.name)
        counting_db.reset_counts()
        count_data = await self._query_data(
            db=counting_db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=OPERATION_MIGRATION_COUNT_QUERY,
        )
        nbr_page_queries_with_count_only = counting_db.count_for(name=SchemaOperationMigrationPageQuery.name)
        counting_db.reset_counts()
        await self._query_data(
            db=counting_db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=OPERATION_MIGRATIONS_QUERY,
        )
        queries_with_causes = dict(counting_db.query_counts)
        counting_db.reset_counts()
        await self._query_data(
            db=counting_db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=OPERATION_MIGRATIONS_QUERY.replace("causes { position cause }", ""),
        )
        queries_without_causes = dict(counting_db.query_counts)

        def counts(data: dict[str, Any]) -> dict[str, dict[int, int]]:
            return {
                edge["node"]["id"]: {
                    operation["node"]["position"]: operation["node"]["migrations"]["count"]
                    for operation in edge["node"]["operations"]["edges"]
                }
                for edge in data["edges"]
            }

        expected_counts = {0: 2, 1: 1, 2: 0}
        for page in (edges_data, count_data):
            assert [len(edge["node"]["operations"]["edges"]) for edge in page["edges"]] == [
                NBR_OPERATIONS,
                NBR_OPERATIONS,
                NBR_OPERATIONS,
            ]
        assert counts(data=edges_data) == {
            applied_1.id: expected_counts,
            failed.id: expected_counts,
            applied_2.id: expected_counts,
        }
        assert counts(data=count_data) == counts(data=edges_data)
        assert (nbr_page_queries_with_edges, nbr_page_queries_with_count_only) == (1, 1)
        assert queries_with_causes == queries_without_causes


MERGED_BRANCH = "branch-with-failing-nodes"
VIEWER_BRANCH = "branch-of-the-viewer"
ROLLED_BACK_BRANCH = "branch-of-a-rolled-back-merge"
NBR_FAILING_TAGS = 12
FAILING_TAGS_TOTAL = 15
"""The total of the validation of the tags, which is higher than the number of tags that it stores."""
TAG_KIND = "TestingTag"
STICKER_KIND = "TestingSticker"
LABEL_KIND = "TestingLabel"
STICKER_DETAIL = "The attribute description has no value"
DELETED_TAG_DETAIL = "tag-deleted does not match the regular expression"
DELETED_STICKER_DETAIL = "The attribute description of sticker-deleted has no value"
ROLLED_BACK_TAG_DETAIL = "tag-of-the-rolled-back-merge does not match the regular expression"
VALIDATION_ERROR = "The validation could not read the nodes"
TAG_WITHOUT_DETAIL = 1
"""The index of the tag for which the validation reported nothing."""
ADMIN = "admin"
VIEWER_OF_OTHER_BRANCHES = "viewer-of-other-branches"
VIEWER_OF_TAGS_AND_LABELS = "viewer-of-tags-and-labels"
VIEWER_OF_STICKERS = "viewer-of-stickers"
VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH = "viewer-of-tags-on-the-default-branch"

FINAL_VALIDATIONS_QUERY = """
query(
  $source_branch: String!
  $validations_limit: Int
  $validations_offset: Int
  $nodes_limit: Int
  $nodes_offset: Int
) {
  InfrahubSchemaChangeMergeApplication(source_branch: $source_branch) {
    id
    final_validations(limit: $validations_limit, offset: $validations_offset) {
      count
      edges {
        node {
          position
          constraint_name
          path
          path_type
          schema_kind
          field_name
          property_name
          result
          error
          failing_nodes(limit: $nodes_limit, offset: $nodes_offset) {
            total
            count
            hidden_count
            edges { node { id kind display_label detail } }
          }
        }
      }
    }
  }
}
"""

STEP_VALIDATIONS_QUERY = """
query($source_branch: String!, $validations_limit: Int, $validations_offset: Int) {
  InfrahubSchemaChangeMergeApplication(source_branch: $source_branch) {
    steps {
      edges {
        node {
          position
          validations(limit: $validations_limit, offset: $validations_offset) {
            count
            edges {
              node {
                id
                position
                field_name
                result
                error
                failing_nodes { total count hidden_count edges { node { id kind display_label detail } } }
              }
            }
          }
        }
      }
    }
  }
}
"""

FAILING_NODES_OF_THE_MERGES_OF_A_SCHEMA_CHANGE_QUERY = """
query($steps_limit: Int) {
  InfrahubSchemaChange(limit: 1, offset: 0) {
    edges {
      node {
        steps(limit: $steps_limit) {
          edges {
            node {
              position
              application {
                type
                source_branch
                steps { edges { node { position schema_change { id } } } }
                final_validations(limit: 2) {
                  edges {
                    node {
                      position
                      failing_nodes(limit: 1) {
                        total
                        count
                        hidden_count
                        edges { node { id kind display_label detail } }
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

MERGE_APPLICATION_QUERY = """
query($source_branch: String!) {
  InfrahubSchemaChangeMergeApplication(source_branch: $source_branch) {
    id
    type
    status
    target_branch
    source_branch
    error
    steps { count edges { node { position direction status summary } } }
    final_validations { count edges { node { position constraint_name path result } } }
  }
}
"""

APPLICATIONS_OF_SCHEMA_CHANGES_QUERY = """
query {
  InfrahubSchemaChange {
    edges {
      node {
        id
        steps { count edges { node { id application { id type } } } }
        operations { edges { node { migrations { count edges { node { id status } } } } } }
      }
    }
  }
}
"""

REBASE_FAILING_NODES_QUERY = """
query($branch: String!) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    final_validations {
      edges {
        node { failing_nodes { total count hidden_count edges { node { id display_label } } } }
      }
    }
  }
}
"""

REBASE_APPLICATION_QUERY = """
query($branch: String!) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    id
    type
    status
    target_branch
    source_branch
    branched_from
    at
    error
    steps {
      count
      edges {
        node {
          position
          direction
          status
          at
          schema_change { id branch }
          migrations { count edges { node { migration_name path status errors } } }
          validations { count edges { node { constraint_name path result failing_nodes { total } } } }
        }
      }
    }
    final_validations { count edges { node { constraint_name path result } } }
  }
}
"""

BRANCH_MERGE_MUTATION = """
mutation($branch: String!) {
  BranchMerge(data: { name: $branch }) { ok }
}
"""


async def _run_graphql(
    db: InfrahubDatabase,
    branch: Branch,
    account_session: AccountSession,
    query: str,
    variables: dict[str, Any] | None = None,
) -> ExecutionResult:
    gql_params = await prepare_graphql_params(db=db, branch=branch, account_session=account_session)
    return await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values=variables or {},
    )


async def _merge_application(
    db: InfrahubDatabase,
    branch: Branch,
    account_session: AccountSession,
    query: str,
    variables: dict[str, Any],
) -> dict[str, Any] | None:
    result = await _run_graphql(db=db, branch=branch, account_session=account_session, query=query, variables=variables)
    assert result.errors is None, f"GraphQL errors: {result.errors}"
    assert result.data
    return result.data["InfrahubSchemaChangeMergeApplication"]


def _kind_copy_of_tag(name: str) -> NodeSchema:
    schema = TAG.duplicate()
    schema.name = name
    schema.label = name
    return schema


def _attribute_outcome(
    *,
    constraint_name: str,
    schema_kind: str,
    field_name: str,
    property_name: str,
    result: SchemaChangeValidationResult = SchemaChangeValidationResult.PASSED,
    error: str | None = None,
    total: int = 0,
    failing_nodes: Sequence[tuple[str, str]] = (),
    causes: Sequence[SchemaItemCause] = (),
) -> ValidationOutcome:
    return ValidationOutcome(
        constraint_name=constraint_name,
        schema_path=SchemaPath(
            path_type=SchemaPathType.ATTRIBUTE,
            schema_kind=schema_kind,
            field_name=field_name,
            property_name=property_name,
        ),
        result=result,
        error=error,
        failing_nodes_total=total,
        failing_node_ids=tuple(node_id for node_id, _ in failing_nodes),
        failing_node_details=tuple(detail for _, detail in failing_nodes),
        causes=tuple(causes),
    )


@dataclass(frozen=True)
class SeededFailingNodes:
    """A merge whose final check stored four validations of nodes of the default branch.

    The first validation failed on twelve tags. The second failed on a sticker that was deleted afterwards and on a
    sticker whose kind became a label afterwards. The third passed and the fourth could not run. The first step of
    the merge holds three validation records, and its last step was skipped and is linked to no schema change. A
    rolled-back merge of another branch stored one validation that failed on a tag that only that branch holds and
    on a tag that was deleted afterwards. A step of each merge is linked to the schema change of the default branch.
    """

    default_branch: Branch
    viewer_branch: Branch
    sessions: dict[str, AccountSession]
    schema_change_id: str
    """The schema change of the default branch that every step of both merges is linked to or read."""

    tag_ids: list[str]
    """In the order in which the first validation stores them; the name of each tag is `tag-<index, two digits>`."""

    relabelled_id: str
    """The sticker whose kind became a label."""

    step_validation_ids: list[str]
    rolled_back_tag_id: str
    rebase_tag_ids: list[str]
    """The failing tags of a refused rebase of the viewer branch: one that this branch created, and one that the default
    branch created after it."""


@dataclass(frozen=True)
class FailingNodePageCase:
    name: str
    variables: dict[str, int]
    expected_indexes: list[int]
    """The index of each tag on the page of the first validation."""


FAILING_NODE_PAGE_CASES: list[FailingNodePageCase] = [
    FailingNodePageCase(name="default_limit", variables={}, expected_indexes=list(range(10))),
    FailingNodePageCase(name="page_after_the_first", variables={"nodes_offset": 10}, expected_indexes=[10, 11]),
    FailingNodePageCase(
        name="limit_and_offset", variables={"nodes_limit": 5, "nodes_offset": 3}, expected_indexes=[3, 4, 5, 6, 7]
    ),
    FailingNodePageCase(name="maximum_limit", variables={"nodes_limit": 100}, expected_indexes=list(range(12))),
    FailingNodePageCase(name="page_past_the_end", variables={"nodes_offset": 12}, expected_indexes=[]),
]

REFUSED_VALIDATION_PAGE_CASES: list[RefusedPageCase] = [
    RefusedPageCase(
        name="final_validations_limit_below_1",
        query=FINAL_VALIDATIONS_QUERY,
        variables={"validations_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="final_validations_limit_above_maximum",
        query=FINAL_VALIDATIONS_QUERY,
        variables={"validations_limit": 501},
        expected_error="limit must be <= 500",
    ),
    RefusedPageCase(
        name="final_validations_offset_below_0",
        query=FINAL_VALIDATIONS_QUERY,
        variables={"validations_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="step_validations_limit_below_1",
        query=STEP_VALIDATIONS_QUERY,
        variables={"validations_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="step_validations_limit_above_maximum",
        query=STEP_VALIDATIONS_QUERY,
        variables={"validations_limit": 501},
        expected_error="limit must be <= 500",
    ),
    RefusedPageCase(
        name="step_validations_offset_below_0",
        query=STEP_VALIDATIONS_QUERY,
        variables={"validations_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="failing_nodes_limit_below_1",
        query=FINAL_VALIDATIONS_QUERY,
        variables={"validations_limit": 1, "nodes_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="failing_nodes_limit_above_maximum",
        query=FINAL_VALIDATIONS_QUERY,
        variables={"validations_limit": 1, "nodes_limit": 101},
        expected_error="limit must be <= 100",
    ),
    RefusedPageCase(
        name="failing_nodes_offset_below_0",
        query=FINAL_VALIDATIONS_QUERY,
        variables={"validations_limit": 1, "nodes_offset": -1},
        expected_error="offset must be >= 0",
    ),
]


class TestSchemaChangeValidationsQuery:
    @pytest.fixture(scope="class")
    async def seeded_failing_nodes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        default_permission_backend_scope_class: None,
        session_admin_scope_class: AccountSession,
    ) -> SeededFailingNodes:
        default_branch = default_branch_scope_class
        await load_schema(
            db=db,
            schema=SchemaRoot(nodes=[TAG, _kind_copy_of_tag(name="Sticker"), _kind_copy_of_tag(name="Label")]),
        )
        sessions = {
            ADMIN: session_admin_scope_class,
            VIEWER_OF_OTHER_BRANCHES: await create_viewer(
                db=db, name=VIEWER_OF_OTHER_BRANCHES, viewable=[("*", "*", PermissionDecision.ALLOW_OTHER)]
            ),
            VIEWER_OF_TAGS_AND_LABELS: await create_viewer(
                db=db,
                name=VIEWER_OF_TAGS_AND_LABELS,
                viewable=[
                    ("Testing", "Tag", PermissionDecision.ALLOW_ALL),
                    ("Testing", "Label", PermissionDecision.ALLOW_ALL),
                ],
            ),
            VIEWER_OF_STICKERS: await create_viewer(
                db=db, name=VIEWER_OF_STICKERS, viewable=[("Testing", "Sticker", PermissionDecision.ALLOW_ALL)]
            ),
            VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH: await create_viewer(
                db=db,
                name=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH,
                viewable=[("Testing", "Tag", PermissionDecision.ALLOW_DEFAULT)],
            ),
        }
        tags = [
            await create_named_node(db=db, branch=default_branch, kind=TAG_KIND, name=f"tag-{index:02}")
            for index in range(NBR_FAILING_TAGS)
        ]
        deleted_tag = await create_named_node(db=db, branch=default_branch, kind=TAG_KIND, name="tag-deleted")
        deleted_sticker = await create_named_node(
            db=db, branch=default_branch, kind=STICKER_KIND, name="sticker-deleted"
        )
        sticker = await create_named_node(db=db, branch=default_branch, kind=STICKER_KIND, name="sticker-1")

        history = await seed_schema_change_history(
            db=db, branches=[BranchHistorySeed(branch=default_branch.name, changes=[SchemaChangeStatus.APPLIED])]
        )
        (main_change,) = history.on_branch(default_branch.name)
        merge = await seed_application_with_steps(
            db=db,
            branch=default_branch.name,
            application_type="merge",
            status="applied",
            at=Timestamp(),
            source_branch=MERGED_BRANCH,
            steps=[
                StepSeed(
                    direction="default_on_branch",
                    status="applied",
                    schema_change_id=main_change.id,
                    validations=[
                        ValidationRecordSeed(field_name="color", result="failed"),
                        ValidationRecordSeed(field_name="name"),
                        ValidationRecordSeed(field_name="height", result="error"),
                    ],
                ),
                StepSeed(direction="default_on_branch", status="applied", schema_change_id=main_change.id),
                StepSeed(
                    direction="branch_on_default",
                    status="skipped",
                    schema_change_id=None,
                    source_schema_change_id=main_change.id,
                ),
            ],
        )
        await build_merge_application_repository(db=db).create_final_validation_records(
            application_id=merge.id,
            validations=[
                _attribute_outcome(
                    constraint_name="attribute.regex.update",
                    schema_kind=TAG_KIND,
                    field_name="name",
                    property_name="regex",
                    result=SchemaChangeValidationResult.FAILED,
                    total=FAILING_TAGS_TOTAL,
                    failing_nodes=[
                        (tag.id, "" if index == TAG_WITHOUT_DETAIL else f"tag-{index:02} does not match")
                        for index, tag in enumerate(tags)
                    ],
                ),
                _attribute_outcome(
                    constraint_name="attribute.optional.update",
                    schema_kind=STICKER_KIND,
                    field_name="description",
                    property_name="optional",
                    result=SchemaChangeValidationResult.FAILED,
                    total=2,
                    failing_nodes=[(deleted_sticker.id, DELETED_STICKER_DETAIL), (sticker.id, STICKER_DETAIL)],
                ),
                _attribute_outcome(
                    constraint_name="attribute.unique.update",
                    schema_kind=TAG_KIND,
                    field_name="name",
                    property_name="unique",
                ),
                _attribute_outcome(
                    constraint_name="attribute.max_length.update",
                    schema_kind=TAG_KIND,
                    field_name="description",
                    property_name="max_length",
                    result=SchemaChangeValidationResult.ERROR,
                    error=VALIDATION_ERROR,
                ),
            ],
        )

        await deleted_tag.delete(db=db)
        await deleted_sticker.delete(db=db)
        kind_change = await NodeDuplicateQuery.init(
            db=db,
            branch=default_branch,
            kind_updates_map={
                STICKER_KIND: SchemaNodeInfo(name="Label", namespace="Testing", labels=[LABEL_KIND], kind=LABEL_KIND)
            },
        )
        await kind_change.execute(db=db)
        viewer_branch = await create_branch(branch_name=VIEWER_BRANCH, db=db)
        rolled_back_branch = await create_branch(branch_name=ROLLED_BACK_BRANCH, db=db)
        rolled_back_tag = await create_named_node(
            db=db, branch=rolled_back_branch, kind=TAG_KIND, name="tag-of-the-rolled-back-merge"
        )
        rolled_back_merge = await seed_application_with_steps(
            db=db,
            branch=default_branch.name,
            application_type="merge",
            status="rolled_back",
            at=Timestamp(),
            source_branch=ROLLED_BACK_BRANCH,
            steps=[StepSeed(direction="default_on_branch", status="rolled_back", schema_change_id=main_change.id)],
        )
        await build_merge_application_repository(db=db).create_final_validation_records(
            application_id=rolled_back_merge.id,
            validations=[
                _attribute_outcome(
                    constraint_name="attribute.regex.update",
                    schema_kind=TAG_KIND,
                    field_name="name",
                    property_name="regex",
                    result=SchemaChangeValidationResult.FAILED,
                    total=2,
                    failing_nodes=[(rolled_back_tag.id, ROLLED_BACK_TAG_DETAIL), (deleted_tag.id, DELETED_TAG_DETAIL)],
                )
            ],
        )
        rebase_tags = [
            await create_named_node(db=db, branch=viewer_branch, kind=TAG_KIND, name="tag-of-the-rebased-branch"),
            await create_named_node(db=db, branch=default_branch, kind=TAG_KIND, name="tag-of-the-default-branch"),
        ]
        rebases = build_rebase_application_repository(db=db)
        rebase = await rebases.create_merge_application(
            target_branch=viewer_branch.name,
            source_branch=default_branch.name,
            branched_from=Timestamp(viewer_branch.get_branched_from()),
            at=Timestamp(),
            steps=[],
            user_id=SYSTEM_USER_ID,
        )
        await rebases.create_final_validation_records(
            application_id=rebase.application_id,
            validations=[
                _attribute_outcome(
                    constraint_name="attribute.regex.update",
                    schema_kind=TAG_KIND,
                    field_name="name",
                    property_name="regex",
                    result=SchemaChangeValidationResult.FAILED,
                    total=2,
                    failing_nodes=[(tag.id, "") for tag in rebase_tags],
                )
            ],
        )
        return SeededFailingNodes(
            default_branch=default_branch,
            viewer_branch=viewer_branch,
            sessions=sessions,
            schema_change_id=main_change.id,
            tag_ids=[tag.id for tag in tags],
            relabelled_id=sticker.id,
            step_validation_ids=merge.steps[0].validation_ids,
            rolled_back_tag_id=rolled_back_tag.id,
            rebase_tag_ids=[tag.id for tag in rebase_tags],
        )

    async def _final_validations(
        self,
        db: InfrahubDatabase,
        seeded: SeededFailingNodes,
        viewer: str,
        branch: Branch | None = None,
        variables: dict[str, int] | None = None,
        source_branch: str = MERGED_BRANCH,
    ) -> dict[str, Any]:
        application = await _merge_application(
            db=db,
            branch=branch or seeded.default_branch,
            account_session=seeded.sessions[viewer],
            query=FINAL_VALIDATIONS_QUERY,
            variables={"source_branch": source_branch, **(variables or {})},
        )
        assert application is not None
        return application["final_validations"]

    def _tag_node(self, seeded: SeededFailingNodes, index: int) -> dict[str, Any]:
        return {
            "node": {
                "id": seeded.tag_ids[index],
                "kind": TAG_KIND,
                "display_label": f"tag-{index:02}",
                "detail": None if index == TAG_WITHOUT_DETAIL else f"tag-{index:02} does not match",
            }
        }

    async def test_validations_of_the_final_check_of_a_merge_have_the_values_of_the_contract(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        validations = await self._final_validations(db=db, seeded=seeded_failing_nodes, viewer=ADMIN)

        no_failing_node = {"total": 0, "count": 0, "hidden_count": 0, "edges": []}
        assert validations["count"] == 4
        assert [
            {key: value for key, value in edge["node"].items() if key != "failing_nodes"}
            for edge in validations["edges"]
        ] == [
            {
                "position": 0,
                "constraint_name": "attribute.regex.update",
                "path": "schema/TestingTag/name/regex",
                "path_type": "ATTRIBUTE",
                "schema_kind": "TestingTag",
                "field_name": "name",
                "property_name": "regex",
                "result": "FAILED",
                "error": None,
            },
            {
                "position": 1,
                "constraint_name": "attribute.optional.update",
                "path": "schema/TestingSticker/description/optional",
                "path_type": "ATTRIBUTE",
                "schema_kind": "TestingSticker",
                "field_name": "description",
                "property_name": "optional",
                "result": "FAILED",
                "error": None,
            },
            {
                "position": 2,
                "constraint_name": "attribute.unique.update",
                "path": "schema/TestingTag/name/unique",
                "path_type": "ATTRIBUTE",
                "schema_kind": "TestingTag",
                "field_name": "name",
                "property_name": "unique",
                "result": "PASSED",
                "error": None,
            },
            {
                "position": 3,
                "constraint_name": "attribute.max_length.update",
                "path": "schema/TestingTag/description/max_length",
                "path_type": "ATTRIBUTE",
                "schema_kind": "TestingTag",
                "field_name": "description",
                "property_name": "max_length",
                "result": "ERROR",
                "error": VALIDATION_ERROR,
            },
        ]
        assert [edge["node"]["failing_nodes"] for edge in validations["edges"][2:]] == [
            no_failing_node,
            no_failing_node,
        ]

    async def test_viewer_who_can_view_the_kind_reads_the_id_the_kind_the_label_and_the_detail_of_each_failing_node(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        validations = await self._final_validations(
            db=db, seeded=seeded_failing_nodes, viewer=VIEWER_OF_TAGS_AND_LABELS, variables={"nodes_limit": 100}
        )

        assert validations["edges"][0]["node"]["failing_nodes"] == {
            "total": FAILING_TAGS_TOTAL,
            "count": NBR_FAILING_TAGS,
            "hidden_count": 0,
            "edges": [self._tag_node(seeded=seeded_failing_nodes, index=index) for index in range(NBR_FAILING_TAGS)],
        }

    async def test_viewer_with_the_view_permission_on_the_default_branch_only_reads_the_nodes_of_a_merge_that_the_default_branch_holds(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        validations = await self._final_validations(
            db=db, seeded=seeded_failing_nodes, viewer=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH
        )

        assert validations["edges"][0]["node"]["failing_nodes"] == {
            "total": FAILING_TAGS_TOTAL,
            "count": NBR_FAILING_TAGS,
            "hidden_count": 0,
            "edges": [self._tag_node(seeded=seeded_failing_nodes, index=index) for index in range(10)],
        }

    async def test_viewer_who_cannot_view_the_kind_reads_the_total_and_the_hidden_count_and_no_node(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        validations = await self._final_validations(db=db, seeded=seeded_failing_nodes, viewer=VIEWER_OF_STICKERS)

        assert validations["edges"][0]["node"]["failing_nodes"] == {
            "total": FAILING_TAGS_TOTAL,
            "count": 0,
            "hidden_count": NBR_FAILING_TAGS,
            "edges": [],
        }

    async def test_viewer_with_the_view_permission_on_other_branches_only_reads_no_node_of_the_default_branch(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        seeded = seeded_failing_nodes

        validations = await self._final_validations(
            db=db, seeded=seeded, viewer=VIEWER_OF_OTHER_BRANCHES, branch=seeded.viewer_branch
        )
        validations_of_admin = await self._final_validations(
            db=db, seeded=seeded, viewer=ADMIN, branch=seeded.viewer_branch
        )

        assert validations["edges"][0]["node"]["failing_nodes"] == {
            "total": FAILING_TAGS_TOTAL,
            "count": 0,
            "hidden_count": NBR_FAILING_TAGS,
            "edges": [],
        }
        assert validations["edges"][1]["node"]["failing_nodes"] == {
            "total": 2,
            "count": 0,
            "hidden_count": 2,
            "edges": [],
        }
        assert validations_of_admin["edges"][0]["node"]["failing_nodes"]["edges"] == [
            self._tag_node(seeded=seeded, index=index) for index in range(10)
        ]

    async def test_deleted_node_is_hidden_and_a_node_whose_kind_changed_returns_its_current_kind_and_label(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        seeded = seeded_failing_nodes

        validations = await self._final_validations(db=db, seeded=seeded, viewer=ADMIN)

        assert validations["edges"][1]["node"]["failing_nodes"] == {
            "total": 2,
            "count": 1,
            "hidden_count": 1,
            "edges": [
                {
                    "node": {
                        "id": seeded.relabelled_id,
                        "kind": LABEL_KIND,
                        "display_label": "sticker-1",
                        "detail": STICKER_DETAIL,
                    }
                },
            ],
        }

    async def test_node_whose_kind_changed_is_read_with_the_view_permission_on_its_current_kind(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        seeded = seeded_failing_nodes

        of_viewer_of_labels = await self._final_validations(db=db, seeded=seeded, viewer=VIEWER_OF_TAGS_AND_LABELS)
        of_viewer_of_stickers = await self._final_validations(db=db, seeded=seeded, viewer=VIEWER_OF_STICKERS)

        assert of_viewer_of_labels["edges"][1]["node"]["failing_nodes"] == {
            "total": 2,
            "count": 1,
            "hidden_count": 1,
            "edges": [
                {
                    "node": {
                        "id": seeded.relabelled_id,
                        "kind": LABEL_KIND,
                        "display_label": "sticker-1",
                        "detail": STICKER_DETAIL,
                    }
                },
            ],
        }
        assert of_viewer_of_stickers["edges"][1]["node"]["failing_nodes"] == {
            "total": 2,
            "count": 0,
            "hidden_count": 2,
            "edges": [],
        }

    async def test_node_of_a_rolled_back_merge_that_only_the_merged_branch_holds_needs_the_view_permission_on_both_branches(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        seeded = seeded_failing_nodes

        of_viewer_of_tags = await self._final_validations(
            db=db, seeded=seeded, viewer=VIEWER_OF_TAGS_AND_LABELS, source_branch=ROLLED_BACK_BRANCH
        )
        of_viewer_of_tags_on_the_default_branch = await self._final_validations(
            db=db, seeded=seeded, viewer=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH, source_branch=ROLLED_BACK_BRANCH
        )
        of_viewer_of_other_branches = await self._final_validations(
            db=db, seeded=seeded, viewer=VIEWER_OF_OTHER_BRANCHES, source_branch=ROLLED_BACK_BRANCH
        )

        assert of_viewer_of_tags["edges"][0]["node"]["failing_nodes"] == {
            "total": 2,
            "count": 1,
            "hidden_count": 1,
            "edges": [
                {
                    "node": {
                        "id": seeded.rolled_back_tag_id,
                        "kind": TAG_KIND,
                        "display_label": "tag-of-the-rolled-back-merge",
                        "detail": ROLLED_BACK_TAG_DETAIL,
                    }
                }
            ],
        }
        assert of_viewer_of_tags_on_the_default_branch["edges"][0]["node"]["failing_nodes"] == {
            "total": 2,
            "count": 0,
            "hidden_count": 2,
            "edges": [],
        }
        assert of_viewer_of_other_branches["edges"][0]["node"]["failing_nodes"] == {
            "total": 2,
            "count": 0,
            "hidden_count": 2,
            "edges": [],
        }

    async def test_failing_nodes_of_a_rebase_need_the_view_permission_on_the_default_branch_and_on_the_rebased_branch(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        seeded = seeded_failing_nodes

        async def failing_nodes_of(viewer: str) -> dict[str, Any]:
            result = await _run_graphql(
                db=db,
                branch=seeded.default_branch,
                account_session=seeded.sessions[viewer],
                query=REBASE_FAILING_NODES_QUERY,
                variables={"branch": VIEWER_BRANCH},
            )
            assert result.errors is None, f"GraphQL errors: {result.errors}"
            assert result.data
            (validation,) = result.data["InfrahubSchemaChangeRebaseApplication"]["final_validations"]["edges"]
            return validation["node"]["failing_nodes"]

        branch_tag_id, default_branch_tag_id = seeded.rebase_tag_ids
        assert await failing_nodes_of(viewer=VIEWER_OF_TAGS_AND_LABELS) == {
            "total": 2,
            "count": 2,
            "hidden_count": 0,
            "edges": [
                {"node": {"id": branch_tag_id, "display_label": "tag-of-the-rebased-branch"}},
                {"node": {"id": default_branch_tag_id, "display_label": "tag-of-the-default-branch"}},
            ],
        }
        hidden = {"total": 2, "count": 0, "hidden_count": 2, "edges": []}
        assert await failing_nodes_of(viewer=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH) == hidden
        assert await failing_nodes_of(viewer=VIEWER_OF_OTHER_BRANCHES) == hidden

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in FAILING_NODE_PAGE_CASES])
    async def test_failing_nodes_come_in_pages_in_the_order_the_validation_stored_them_with_their_counts(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes, test_case: FailingNodePageCase
    ) -> None:
        validations = await self._final_validations(
            db=db, seeded=seeded_failing_nodes, viewer=ADMIN, variables=test_case.variables
        )

        assert validations["edges"][0]["node"]["failing_nodes"] == {
            "total": FAILING_TAGS_TOTAL,
            "count": NBR_FAILING_TAGS,
            "hidden_count": 0,
            "edges": [self._tag_node(seeded=seeded_failing_nodes, index=index) for index in test_case.expected_indexes],
        }

    async def test_validations_of_the_final_check_come_in_pages_in_the_order_of_position_with_their_count(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        middle_page = await self._final_validations(
            db=db,
            seeded=seeded_failing_nodes,
            viewer=ADMIN,
            variables={"validations_limit": 2, "validations_offset": 1},
        )
        page_past_the_end = await self._final_validations(
            db=db, seeded=seeded_failing_nodes, viewer=ADMIN, variables={"validations_offset": 4}
        )

        assert (middle_page["count"], [edge["node"]["position"] for edge in middle_page["edges"]]) == (4, [1, 2])
        assert page_past_the_end == {"count": 4, "edges": []}

    async def test_validations_of_a_step_come_in_pages_with_their_count_and_a_step_without_one_has_an_empty_page(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        seeded = seeded_failing_nodes
        failed_id, passed_id, error_id = seeded.step_validation_ids

        async def step_validations(variables: dict[str, int]) -> dict[int, dict[str, Any]]:
            application = await _merge_application(
                db=db,
                branch=seeded.default_branch,
                account_session=seeded.sessions[ADMIN],
                query=STEP_VALIDATIONS_QUERY,
                variables={"source_branch": MERGED_BRANCH, **variables},
            )
            assert application is not None
            return {step["node"]["position"]: step["node"]["validations"] for step in application["steps"]["edges"]}

        first_page = await step_validations(variables={"validations_limit": 2})
        second_page = await step_validations(variables={"validations_limit": 2, "validations_offset": 2})

        no_failing_node = {"total": 0, "count": 0, "hidden_count": 0, "edges": []}
        assert first_page == {
            0: {
                "count": 3,
                "edges": [
                    {
                        "node": {
                            "id": failed_id,
                            "position": 0,
                            "field_name": "color",
                            "result": "FAILED",
                            "error": None,
                            "failing_nodes": {"total": 1, "count": 0, "hidden_count": 1, "edges": []},
                        }
                    },
                    {
                        "node": {
                            "id": passed_id,
                            "position": 1,
                            "field_name": "name",
                            "result": "PASSED",
                            "error": None,
                            "failing_nodes": no_failing_node,
                        }
                    },
                ],
            },
            1: {"count": 0, "edges": []},
            2: {"count": 0, "edges": []},
        }
        assert second_page == {
            0: {
                "count": 3,
                "edges": [
                    {
                        "node": {
                            "id": error_id,
                            "position": 2,
                            "field_name": "height",
                            "result": "ERROR",
                            "error": VALIDATION_ERROR,
                            "failing_nodes": no_failing_node,
                        }
                    }
                ],
            },
            1: {"count": 0, "edges": []},
            2: {"count": 0, "edges": []},
        }

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in REFUSED_VALIDATION_PAGE_CASES])
    async def test_out_of_range_limit_or_offset_of_validations_and_failing_nodes_is_refused(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes, test_case: RefusedPageCase
    ) -> None:
        result = await _run_graphql(
            db=db,
            branch=seeded_failing_nodes.default_branch,
            account_session=seeded_failing_nodes.sessions[ADMIN],
            query=test_case.query,
            variables={"source_branch": MERGED_BRANCH, **test_case.variables},
        )

        assert result.errors
        assert [error.message for error in result.errors] == [test_case.expected_error]

    async def test_merge_counts_and_failure_totals_load_neither_steps_nor_failing_nodes(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        application = await _merge_application(
            db=counting_db,
            branch=seeded_failing_nodes.default_branch,
            account_session=seeded_failing_nodes.sessions[ADMIN],
            query="""
              query($source_branch: String!) {
                InfrahubSchemaChangeMergeApplication(source_branch: $source_branch) {
                  steps { count }
                  final_validations { edges { node { failing_nodes { failures: total } } } }
                }
              }
            """,
            variables={"source_branch": MERGED_BRANCH},
        )
        assert application == {
            "steps": {"count": 3},
            "final_validations": {
                "edges": [{"node": {"failing_nodes": {"failures": total}}} for total in (FAILING_TAGS_TOTAL, 2, 0, 0)]
            },
        }
        assert counting_db.count_for("schema-change-merge-application") == 1
        assert counting_db.items_for(name="schema-change-merge-application", column="steps") == 0
        assert counting_db.count_for("schema-change-step-page") == 1
        assert counting_db.items_for(name="schema-change-step-page", column="records") == 0
        assert counting_db.count_for("schema-change-validation-failing-node-totals") == 1
        assert counting_db.rows_for("schema-change-validation-failing-node-totals") == 4
        assert counting_db.count_for("schema-change-validation-failing-nodes") == 0
        assert counting_db.count_for("node_list_get_stored_labels") == 0

    async def test_a_page_of_validations_runs_the_same_number_of_queries_whatever_its_number_of_validations(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        async def count_queries(limit: int) -> tuple[list[int], int]:
            counting_db.reset_counts()
            validations = await self._final_validations(
                db=counting_db, seeded=seeded_failing_nodes, viewer=ADMIN, variables={"validations_limit": limit}
            )
            return (
                [edge["node"]["failing_nodes"]["count"] for edge in validations["edges"]],
                sum(counting_db.query_counts.values()),
            )

        # A missing node costs a read on each other branch of the scope, so both pages hold the deleted sticker.
        await count_queries(limit=2)
        counts_of_two_validations, nbr_queries_of_two_validations = await count_queries(limit=2)
        counts_of_four_validations, nbr_queries_of_four_validations = await count_queries(limit=4)

        assert (counts_of_two_validations, counts_of_four_validations) == (
            [NBR_FAILING_TAGS, 1],
            [NBR_FAILING_TAGS, 1, 0, 0],
        )
        assert nbr_queries_of_two_validations > 0
        assert nbr_queries_of_four_validations == nbr_queries_of_two_validations

    async def test_failing_nodes_of_the_merges_of_a_schema_change_are_read_with_one_query_and_one_read_per_branch(
        self, db: InfrahubDatabase, seeded_failing_nodes: SeededFailingNodes
    ) -> None:
        seeded = seeded_failing_nodes
        counting_db = CountingInfrahubDatabase.from_db(db=db)

        async def read_steps(steps_limit: int) -> tuple[list[dict[str, Any]], dict[str, int]]:
            counting_db.reset_counts()
            result = await _run_graphql(
                db=counting_db,
                branch=seeded.default_branch,
                account_session=seeded.sessions[ADMIN],
                query=FAILING_NODES_OF_THE_MERGES_OF_A_SCHEMA_CHANGE_QUERY,
                variables={"steps_limit": steps_limit},
            )
            assert result.errors is None, f"GraphQL errors: {result.errors}"
            assert result.data
            (schema_change,) = result.data["InfrahubSchemaChange"]["edges"]
            return [edge["node"] for edge in schema_change["node"]["steps"]["edges"]], dict(counting_db.query_counts)

        await read_steps(steps_limit=4)
        steps_of_one_merge, queries_of_one_merge = await read_steps(steps_limit=3)
        steps_of_two_merges, queries_of_two_merges = await read_steps(steps_limit=4)

        schema_change = {"id": seeded.schema_change_id}
        merge = {
            "type": "MERGE",
            "source_branch": MERGED_BRANCH,
            "steps": {
                "edges": [
                    {"node": {"position": 0, "schema_change": schema_change}},
                    {"node": {"position": 1, "schema_change": schema_change}},
                    {"node": {"position": 2, "schema_change": None}},
                ]
            },
            "final_validations": {
                "edges": [
                    {
                        "node": {
                            "position": 0,
                            "failing_nodes": {
                                "total": FAILING_TAGS_TOTAL,
                                "count": NBR_FAILING_TAGS,
                                "hidden_count": 0,
                                "edges": [self._tag_node(seeded=seeded, index=0)],
                            },
                        }
                    },
                    {
                        "node": {
                            "position": 1,
                            "failing_nodes": {
                                "total": 2,
                                "count": 1,
                                "hidden_count": 1,
                                "edges": [
                                    {
                                        "node": {
                                            "id": seeded.relabelled_id,
                                            "kind": LABEL_KIND,
                                            "display_label": "sticker-1",
                                            "detail": STICKER_DETAIL,
                                        }
                                    }
                                ],
                            },
                        }
                    },
                ]
            },
        }
        steps_of_the_first_merge = [
            {
                "position": 0,
                "application": {
                    "type": "LOAD",
                    "source_branch": None,
                    "steps": {"edges": [{"node": {"position": 0, "schema_change": schema_change}}]},
                    "final_validations": {"edges": []},
                },
            },
            {"position": 0, "application": merge},
            {"position": 1, "application": merge},
        ]
        rolled_back_merge = {
            "type": "MERGE",
            "source_branch": ROLLED_BACK_BRANCH,
            "steps": {"edges": [{"node": {"position": 0, "schema_change": schema_change}}]},
            "final_validations": {
                "edges": [
                    {
                        "node": {
                            "position": 0,
                            "failing_nodes": {
                                "total": 2,
                                "count": 1,
                                "hidden_count": 1,
                                "edges": [
                                    {
                                        "node": {
                                            "id": seeded.rolled_back_tag_id,
                                            "kind": TAG_KIND,
                                            "display_label": "tag-of-the-rolled-back-merge",
                                            "detail": ROLLED_BACK_TAG_DETAIL,
                                        }
                                    }
                                ],
                            },
                        }
                    }
                ]
            },
        }
        assert steps_of_one_merge == steps_of_the_first_merge
        assert steps_of_two_merges == [*steps_of_the_first_merge, {"position": 0, "application": rolled_back_merge}]
        queries_of_the_page = {
            "account_global_permissions": 1,
            "account_object_permissions": 1,
            "schema-change-list": 1,
            "schema-change-step-with-application-page": 1,
            "schema-change-step-page": 1,
            "schema-change-step-schema-change": 1,
            "schema-change-application-validation-page": 1,
            "schema-change-validation-failing-nodes": 1,
            # The merged branch of the first merge no longer exists, so its read only looks up the branch.
            "branch_get_by_name": 1,
        }
        assert queries_of_one_merge == {**queries_of_the_page, "node_list_get_stored_labels": 1}
        # The second merge adds a read of its merged branch, for the tag that the default branch does not hold.
        assert queries_of_two_merges == {**queries_of_the_page, "node_list_get_stored_labels": 2}


BRANCH_MERGING = "branch-merging"
BRANCH_REFUSED = "branch-refused"
BRANCH_FAILED = "branch-failed"
BRANCH_ROLLED_BACK = "branch-rolled-back"
BRANCH_MERGED_AND_DELETED = "branch-merged-and-deleted"
BRANCH_WAITING_FOR_ITS_REBASE = "branch-waiting-for-its-rebase"
BRANCH_NEVER_MERGED = "branch-never-merged"
REFUSAL_ERROR = "The merge of the branch was refused: the schema change 'testcar_color_update' (version 2) fails"
FAILURE_ERROR = "Failed to merge branch 'branch-failed': the final check failed"


@dataclass(frozen=True)
class StoredMergeCase:
    name: str
    source_branch: str
    expected_status: str
    expected_error: str | None
    expected_step_statuses: list[str]


STORED_MERGE_CASES: list[StoredMergeCase] = [
    StoredMergeCase(
        name="during_a_merge",
        source_branch=BRANCH_MERGING,
        expected_status="RUNNING",
        expected_error=None,
        expected_step_statuses=["APPLIED", "RUNNING"],
    ),
    StoredMergeCase(
        name="after_a_refused_merge",
        source_branch=BRANCH_REFUSED,
        expected_status="REFUSED",
        expected_error=REFUSAL_ERROR,
        expected_step_statuses=["NOT_REACHED", "NOT_REACHED"],
    ),
    StoredMergeCase(
        name="after_a_failed_merge",
        source_branch=BRANCH_FAILED,
        expected_status="FAILED",
        expected_error=FAILURE_ERROR,
        expected_step_statuses=["APPLIED", "FAILED"],
    ),
    StoredMergeCase(
        name="after_a_merge_that_was_rolled_back",
        source_branch=BRANCH_ROLLED_BACK,
        expected_status="ROLLED_BACK",
        expected_error=FAILURE_ERROR,
        expected_step_statuses=["ROLLED_BACK", "FAILED"],
    ),
]


@dataclass(frozen=True)
class SeededMerges:
    default_branch: Branch
    other_branch: Branch
    application_ids: dict[str, str]
    """The ID of the application of the latest merge of each branch, by the name of the branch."""


class TestSchemaChangeMergeApplicationQuery:
    @pytest.fixture(scope="class")
    async def seeded_merges(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
    ) -> SeededMerges:
        default_branch = default_branch_scope_class
        history = await seed_schema_change_history(
            db=db,
            branches=[BranchHistorySeed(branch=BRANCH_NEVER_MERGED, changes=[SchemaChangeStatus.APPLIED] * 2)],
        )
        first_change, second_change = history.on_branch(BRANCH_NEVER_MERGED)

        async def seed_merge(
            source_branch: str,
            status: str,
            step_statuses: Sequence[str],
            error: str | None = None,
            final_validations: Sequence[ValidationRecordSeed] = (),
        ) -> str:
            merge_at = Timestamp()
            application = await seed_application_with_steps(
                db=db,
                branch=default_branch.name,
                application_type="merge",
                status=status,
                at=merge_at,
                source_branch=source_branch,
                error=error,
                final_validations=final_validations,
                steps=[
                    StepSeed(direction="branch_on_default", status=step_status, schema_change_id=schema_change.id)
                    for step_status, schema_change in zip(step_statuses, (first_change, second_change), strict=True)
                ],
            )
            return application.id

        application_ids: dict[str, str] = {}
        for branch_name in (
            BRANCH_MERGED_AND_DELETED,
            BRANCH_MERGING,
            BRANCH_REFUSED,
            BRANCH_FAILED,
            BRANCH_ROLLED_BACK,
            BRANCH_WAITING_FOR_ITS_REBASE,
            BRANCH_NEVER_MERGED,
        ):
            await create_branch(branch_name=branch_name, db=db)
        application_ids[BRANCH_MERGING] = await seed_merge(
            source_branch=BRANCH_MERGING, status="running", step_statuses=["applied", "running"]
        )
        application_ids[BRANCH_REFUSED] = await seed_merge(
            source_branch=BRANCH_REFUSED,
            status="refused",
            step_statuses=["not_reached", "not_reached"],
            error=REFUSAL_ERROR,
        )
        application_ids[BRANCH_FAILED] = await seed_merge(
            source_branch=BRANCH_FAILED, status="failed", step_statuses=["applied", "failed"], error=FAILURE_ERROR
        )
        application_ids[BRANCH_ROLLED_BACK] = await seed_merge(
            source_branch=BRANCH_ROLLED_BACK,
            status="rolled_back",
            step_statuses=["rolled_back", "failed"],
            error=FAILURE_ERROR,
        )
        application_ids[BRANCH_MERGED_AND_DELETED] = await seed_merge(
            source_branch=BRANCH_MERGED_AND_DELETED,
            status="applied",
            step_statuses=["applied", "applied"],
            final_validations=[ValidationRecordSeed(field_name="color"), ValidationRecordSeed(field_name="name")],
        )
        await delete_branch(db=db, branch_name=BRANCH_MERGED_AND_DELETED)

        branch_waiting_for_its_rebase = await Branch.get_by_name(db=db, name=BRANCH_WAITING_FOR_ITS_REBASE)
        branch_waiting_for_its_rebase.status = BranchStatus.NEED_UPGRADE_REBASE
        await branch_waiting_for_its_rebase.save(db=db)
        return SeededMerges(
            default_branch=default_branch,
            other_branch=await Branch.get_by_name(db=db, name=BRANCH_NEVER_MERGED),
            application_ids=application_ids,
        )

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in STORED_MERGE_CASES])
    async def test_query_returns_the_application_of_the_latest_merge_of_a_branch_whatever_its_status(
        self,
        db: InfrahubDatabase,
        session_admin_scope_class: AccountSession,
        seeded_merges: SeededMerges,
        test_case: StoredMergeCase,
    ) -> None:
        application = await _merge_application(
            db=db,
            branch=seeded_merges.default_branch,
            account_session=session_admin_scope_class,
            query=MERGE_APPLICATION_QUERY,
            variables={"source_branch": test_case.source_branch},
        )

        assert application == {
            "id": seeded_merges.application_ids[test_case.source_branch],
            "type": "MERGE",
            "status": test_case.expected_status,
            "target_branch": seeded_merges.default_branch.name,
            "source_branch": test_case.source_branch,
            "error": test_case.expected_error,
            "steps": {
                "count": 2,
                "edges": [
                    {
                        "node": {
                            "position": position,
                            "direction": "BRANCH_ON_DEFAULT",
                            "status": status,
                            "summary": SEEDED_SUMMARY,
                        }
                    }
                    for position, status in enumerate(test_case.expected_step_statuses)
                ],
            },
            "final_validations": {"count": 0, "edges": []},
        }

    async def test_query_returns_the_application_of_a_merged_branch_after_the_branch_is_deleted(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_merges: SeededMerges
    ) -> None:
        with pytest.raises(BranchNotFoundError, match=rf"^Branch: {re.escape(BRANCH_MERGED_AND_DELETED)} not found\.$"):
            await Branch.get_by_name(db=db, name=BRANCH_MERGED_AND_DELETED)

        application = await _merge_application(
            db=db,
            branch=seeded_merges.default_branch,
            account_session=session_admin_scope_class,
            query=MERGE_APPLICATION_QUERY,
            variables={"source_branch": BRANCH_MERGED_AND_DELETED},
        )

        assert application == {
            "id": seeded_merges.application_ids[BRANCH_MERGED_AND_DELETED],
            "type": "MERGE",
            "status": "APPLIED",
            "target_branch": seeded_merges.default_branch.name,
            "source_branch": BRANCH_MERGED_AND_DELETED,
            "error": None,
            "steps": {
                "count": 2,
                "edges": [
                    {
                        "node": {
                            "position": position,
                            "direction": "BRANCH_ON_DEFAULT",
                            "status": "APPLIED",
                            "summary": SEEDED_SUMMARY,
                        }
                    }
                    for position in range(2)
                ],
            },
            "final_validations": {
                "count": 2,
                "edges": [
                    {
                        "node": {
                            "position": position,
                            "constraint_name": "attribute.optional.update",
                            "path": f"schema/TestCar/{field_name}/optional",
                            "result": "PASSED",
                        }
                    }
                    for position, field_name in enumerate(["color", "name"])
                ],
            },
        }

    async def test_query_returns_the_same_application_from_a_request_on_another_branch(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_merges: SeededMerges
    ) -> None:
        application = await _merge_application(
            db=db,
            branch=seeded_merges.other_branch,
            account_session=session_admin_scope_class,
            query=MERGE_APPLICATION_QUERY,
            variables={"source_branch": BRANCH_REFUSED},
        )

        assert application is not None
        assert (application["id"], application["status"], application["error"]) == (
            seeded_merges.application_ids[BRANCH_REFUSED],
            "REFUSED",
            REFUSAL_ERROR,
        )

    async def test_query_returns_nothing_for_a_branch_that_was_never_merged_and_for_a_name_that_no_branch_has(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_merges: SeededMerges
    ) -> None:
        applications = [
            await _merge_application(
                db=db,
                branch=seeded_merges.default_branch,
                account_session=session_admin_scope_class,
                query=MERGE_APPLICATION_QUERY,
                variables={"source_branch": source_branch},
            )
            for source_branch in (BRANCH_NEVER_MERGED, "name-of-no-branch")
        ]

        assert applications == [None, None]

    async def test_query_returns_nothing_after_a_merge_refused_because_the_branch_waits_for_its_rebase_after_an_upgrade(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_merges: SeededMerges
    ) -> None:
        merge = await _run_graphql(
            db=db,
            branch=seeded_merges.default_branch,
            account_session=session_admin_scope_class,
            query=BRANCH_MERGE_MUTATION,
            variables={"branch": BRANCH_WAITING_FOR_ITS_REBASE},
        )
        assert merge.errors
        assert [error.message for error in merge.errors] == [
            "Cannot merge branch 'branch-waiting-for-its-rebase' with status 'NEED_UPGRADE_REBASE'"
        ]

        application = await _merge_application(
            db=db,
            branch=seeded_merges.default_branch,
            account_session=session_admin_scope_class,
            query=MERGE_APPLICATION_QUERY,
            variables={"source_branch": BRANCH_WAITING_FOR_ITS_REBASE},
        )

        assert application is None
        assert (await Branch.get_by_name(db=db, name=BRANCH_WAITING_FOR_ITS_REBASE)).status is (
            BranchStatus.NEED_UPGRADE_REBASE
        )

    async def test_query_refuses_a_request_that_is_not_authenticated(
        self, db: InfrahubDatabase, seeded_merges: SeededMerges
    ) -> None:
        result = await _run_graphql(
            db=db,
            branch=seeded_merges.default_branch,
            account_session=AccountSession(authenticated=False, account_id="anonymous", auth_type=AuthType.NONE),
            query=MERGE_APPLICATION_QUERY,
            variables={"source_branch": BRANCH_REFUSED},
        )

        assert result.errors
        assert [error.message for error in result.errors] == ["Authentication is required to perform this operation"]
        assert result.data == {"InfrahubSchemaChangeMergeApplication": None}


BRANCH_WITH_AN_APPLIED_REBASE = "branch-with-an-applied-rebase"
BRANCH_WITH_A_REFUSED_REBASE = "branch-with-a-refused-rebase"
BRANCH_WITH_A_ROLLED_BACK_REBASE = "branch-with-a-rolled-back-rebase"
BRANCH_NEVER_REBASED = "branch-never-rebased"
REBASED_BRANCHES = (BRANCH_WITH_AN_APPLIED_REBASE, BRANCH_WITH_A_REFUSED_REBASE, BRANCH_WITH_A_ROLLED_BACK_REBASE)
REBASE_REFUSAL_ERROR = (
    "The rebase of the branch was refused: the schema change 'testcar_color_update' (version 1) fails"
)
REBASE_FAILURE_ERROR = "The rebase of the branch failed: the migration node.attribute.add failed"
NBR_NODES_THAT_REFUSE_THE_REBASE = 2


def _records(*nodes: dict[str, Any]) -> dict[str, Any]:
    """Return the page that holds these records only."""
    return {"count": len(nodes), "edges": [{"node": node} for node in nodes]}


def _color_migration(status: str, errors: Sequence[str] = ()) -> dict[str, Any]:
    return {
        "migration_name": "node.attribute.add",
        "path": "schema/TestCar/color",
        "status": status,
        "errors": list(errors),
    }


COLOR_VALIDATION = {"constraint_name": "attribute.optional.update", "path": "schema/TestCar/color/optional"}
PASSED_STEP_VALIDATION = {**COLOR_VALIDATION, "result": "PASSED", "failing_nodes": {"total": 0}}


@dataclass(frozen=True)
class ExpectedRebaseStep:
    status: str
    seconds_after_the_rebase_time: int | None
    """Not set for a step that did not start."""

    migrations: dict[str, Any]
    validations: dict[str, Any]


@dataclass(frozen=True)
class StoredRebaseCase:
    name: str
    branch: str
    expected_status: str
    expected_error: str | None
    expected_steps: list[ExpectedRebaseStep]
    """The step of the schema change of the default branch, then the step of the schema change of the branch."""

    expected_final_validations: dict[str, Any]


STORED_REBASE_CASES: list[StoredRebaseCase] = [
    StoredRebaseCase(
        name="after_an_applied_rebase",
        branch=BRANCH_WITH_AN_APPLIED_REBASE,
        expected_status="APPLIED",
        expected_error=None,
        expected_steps=[
            ExpectedRebaseStep(
                status="APPLIED",
                seconds_after_the_rebase_time=seconds,
                migrations=_records(_color_migration(status="WAITING")),
                validations=_records(PASSED_STEP_VALIDATION),
            )
            for seconds in (1, 2)
        ],
        expected_final_validations=_records({**COLOR_VALIDATION, "result": "PASSED"}),
    ),
    StoredRebaseCase(
        name="after_a_refused_rebase",
        branch=BRANCH_WITH_A_REFUSED_REBASE,
        expected_status="REFUSED",
        expected_error=REBASE_REFUSAL_ERROR,
        expected_steps=[
            ExpectedRebaseStep(
                status="NOT_REACHED",
                seconds_after_the_rebase_time=None,
                migrations=_records(),
                validations=_records(
                    {
                        **COLOR_VALIDATION,
                        "result": "FAILED",
                        "failing_nodes": {"total": NBR_NODES_THAT_REFUSE_THE_REBASE},
                    }
                ),
            ),
            ExpectedRebaseStep(
                status="NOT_REACHED",
                seconds_after_the_rebase_time=None,
                migrations=_records(),
                validations=_records(PASSED_STEP_VALIDATION),
            ),
        ],
        expected_final_validations=_records(),
    ),
    StoredRebaseCase(
        name="after_a_rebase_that_was_rolled_back",
        branch=BRANCH_WITH_A_ROLLED_BACK_REBASE,
        expected_status="ROLLED_BACK",
        expected_error=REBASE_FAILURE_ERROR,
        expected_steps=[
            ExpectedRebaseStep(
                status="ROLLED_BACK",
                seconds_after_the_rebase_time=1,
                migrations=_records(_color_migration(status="ROLLED_BACK")),
                validations=_records(PASSED_STEP_VALIDATION),
            ),
            ExpectedRebaseStep(
                status="FAILED",
                seconds_after_the_rebase_time=2,
                migrations=_records(_color_migration(status="FAILED", errors=[REBASE_FAILURE_ERROR])),
                validations=_records(PASSED_STEP_VALIDATION),
            ),
        ],
        expected_final_validations=_records(),
    ),
]


@dataclass(frozen=True)
class SeededRebases:
    default_branch: Branch
    other_branch: Branch
    """A branch that was never rebased."""

    main_change: SeededSchemaChange
    branch_changes: dict[str, SeededSchemaChange]
    """The one schema change of each rebased branch, by the name of the branch."""

    application_ids: dict[str, str]
    """The ID of the application of the rebase of each branch, by the name of the branch."""

    branched_from: Timestamp
    rebase_at: Timestamp
    main_history_before_the_rebases: list[dict[str, Any]]


async def _applications_of_schema_changes(
    db: InfrahubDatabase, branch: Branch, account_session: AccountSession
) -> list[dict[str, Any]]:
    """Return each schema change of the branch with its steps and the migrations that its operations caused."""
    result = await _run_graphql(
        db=db, branch=branch, account_session=account_session, query=APPLICATIONS_OF_SCHEMA_CHANGES_QUERY
    )
    assert result.errors is None, f"GraphQL errors: {result.errors}"
    assert result.data
    return [edge["node"] for edge in result.data["InfrahubSchemaChange"]["edges"]]


def _color_outcome(*, result: SchemaChangeValidationResult, total: int = 0) -> ValidationOutcome:
    return _attribute_outcome(
        constraint_name="attribute.optional.update",
        schema_kind="TestCar",
        field_name="color",
        property_name="optional",
        result=result,
        total=total,
        causes=[stated_cause(position=0)],
    )


class TestSchemaChangeRebaseApplicationQuery:
    @pytest.fixture(scope="class")
    async def seeded_rebases(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
    ) -> SeededRebases:
        """Store an applied, a refused and a rolled-back rebase, each of one schema change of main and one of its branch."""
        default_branch = default_branch_scope_class
        for branch_name in (*REBASED_BRANCHES, BRANCH_NEVER_REBASED):
            await create_branch(branch_name=branch_name, db=db)
        history = await seed_schema_change_history(
            db=db,
            branches=[
                BranchHistorySeed(
                    branch=default_branch.name,
                    changes=[SchemaChangeStatus.APPLIED],
                    migrations=[MigrationSeed(migration=attribute_migration(causes=[stated_cause(position=0)]))],
                ),
                *(
                    BranchHistorySeed(branch=branch_name, changes=[SchemaChangeStatus.APPLIED])
                    for branch_name in REBASED_BRANCHES
                ),
            ],
        )
        (main_change,) = history.on_branch(default_branch.name)
        branch_changes = {branch_name: history.on_branch(branch_name)[0] for branch_name in REBASED_BRANCHES}
        main_history_before_the_rebases = await _applications_of_schema_changes(
            db=db, branch=default_branch, account_session=session_admin_scope_class
        )
        rebases = build_rebase_application_repository(db=db)
        records = build_schema_change_repository(db=db)
        rebase_at = Timestamp()
        branched_from = rebase_at.subtract(hours=1)

        def planned_steps(branch_name: str) -> list[PlannedStep]:
            return [
                replace(
                    build_direct_planned_step(schema_change_id=change.id, operations=change.operations),
                    direction=direction,
                )
                for change, direction in (
                    (main_change, SchemaChangeStepDirection.DEFAULT_ON_BRANCH),
                    (branch_changes[branch_name], SchemaChangeStepDirection.BRANCH_ON_DEFAULT),
                )
            ]

        applied = await store_applied_rebase(
            db=db,
            default_branch=default_branch.name,
            branch=BRANCH_WITH_AN_APPLIED_REBASE,
            branched_from=branched_from,
            at=rebase_at,
            steps=planned_steps(BRANCH_WITH_AN_APPLIED_REBASE),
        )

        refused = await rebases.create_merge_application(
            target_branch=BRANCH_WITH_A_REFUSED_REBASE,
            source_branch=default_branch.name,
            branched_from=branched_from,
            at=rebase_at,
            steps=planned_steps(BRANCH_WITH_A_REFUSED_REBASE),
            user_id=SYSTEM_USER_ID,
        )
        refused_step_id, passed_step_id = refused.step_ids
        await rebases.create_step_validation_records(
            validations={
                refused_step_id: [
                    _color_outcome(result=SchemaChangeValidationResult.FAILED, total=NBR_NODES_THAT_REFUSE_THE_REBASE)
                ],
                passed_step_id: [_color_outcome(result=SchemaChangeValidationResult.PASSED)],
            }
        )
        assert await rebases.close_merge_application(
            application_id=refused.application_id,
            status=SchemaChangeApplicationStatus.REFUSED,
            error=REBASE_REFUSAL_ERROR,
            user_id=SYSTEM_USER_ID,
        )

        rolled_back = await rebases.create_merge_application(
            target_branch=BRANCH_WITH_A_ROLLED_BACK_REBASE,
            source_branch=default_branch.name,
            branched_from=branched_from,
            at=rebase_at,
            steps=planned_steps(BRANCH_WITH_A_ROLLED_BACK_REBASE),
            user_id=SYSTEM_USER_ID,
        )
        await rebases.create_step_validation_records(
            validations={
                step_id: [_color_outcome(result=SchemaChangeValidationResult.PASSED)]
                for step_id in rolled_back.step_ids
            }
        )
        applied_step_id, failed_step_id = rolled_back.step_ids
        for seconds, step_id, migration_status in (
            (1, applied_step_id, SchemaChangeMigrationStatus.APPLIED),
            (2, failed_step_id, SchemaChangeMigrationStatus.RUNNING),
        ):
            assert await rebases.mark_step_running(step_id=step_id, at=rebase_at.add(seconds=seconds))
            await records.create_migration_records(
                step_id=step_id, migrations=[attribute_migration(causes=[stated_cause(position=0)])]
            )
            await records.set_migration_records_status(
                step_id=step_id, positions=[0], status=migration_status, nbr_migrations_executed=None, errors=[]
            )
        assert await rebases.mark_step_applied(step_id=applied_step_id)
        assert await rebases.close_merge_application(
            application_id=rolled_back.application_id,
            status=SchemaChangeApplicationStatus.ROLLED_BACK,
            error=REBASE_FAILURE_ERROR,
            user_id=SYSTEM_USER_ID,
        )
        return SeededRebases(
            default_branch=default_branch,
            other_branch=await Branch.get_by_name(db=db, name=BRANCH_NEVER_REBASED),
            main_change=main_change,
            branch_changes=branch_changes,
            application_ids={
                BRANCH_WITH_AN_APPLIED_REBASE: applied.application_id,
                BRANCH_WITH_A_REFUSED_REBASE: refused.application_id,
                BRANCH_WITH_A_ROLLED_BACK_REBASE: rolled_back.application_id,
            },
            branched_from=branched_from,
            rebase_at=rebase_at,
            main_history_before_the_rebases=main_history_before_the_rebases,
        )

    async def _rebase_application(
        self, db: InfrahubDatabase, request_branch: Branch, account_session: AccountSession, branch: str
    ) -> dict[str, Any] | None:
        result = await _run_graphql(
            db=db,
            branch=request_branch,
            account_session=account_session,
            query=REBASE_APPLICATION_QUERY,
            variables={"branch": branch},
        )
        assert result.errors is None, f"GraphQL errors: {result.errors}"
        assert result.data
        return result.data["InfrahubSchemaChangeRebaseApplication"]

    @pytest.mark.parametrize("test_case", [pytest.param(case, id=case.name) for case in STORED_REBASE_CASES])
    async def test_query_returns_the_application_of_the_rebase_of_a_branch_with_its_steps_migrations_and_validations(
        self,
        db: InfrahubDatabase,
        session_admin_scope_class: AccountSession,
        seeded_rebases: SeededRebases,
        test_case: StoredRebaseCase,
    ) -> None:
        application = await self._rebase_application(
            db=db,
            request_branch=seeded_rebases.default_branch,
            account_session=session_admin_scope_class,
            branch=test_case.branch,
        )

        default_branch_name = seeded_rebases.default_branch.name
        applied_changes = [
            ("DEFAULT_ON_BRANCH", {"id": seeded_rebases.main_change.id, "branch": default_branch_name}),
            (
                "BRANCH_ON_DEFAULT",
                {"id": seeded_rebases.branch_changes[test_case.branch].id, "branch": test_case.branch},
            ),
        ]
        assert application == {
            "id": seeded_rebases.application_ids[test_case.branch],
            "type": "REBASE",
            "status": test_case.expected_status,
            "target_branch": test_case.branch,
            "source_branch": default_branch_name,
            "branched_from": seeded_rebases.branched_from.to_datetime().isoformat(),
            "at": seeded_rebases.rebase_at.to_datetime().isoformat(),
            "error": test_case.expected_error,
            "steps": _records(
                *(
                    {
                        "position": position,
                        "direction": direction,
                        "status": step.status,
                        "at": seeded_rebases.rebase_at.add(seconds=step.seconds_after_the_rebase_time)
                        .to_datetime()
                        .isoformat()
                        if step.seconds_after_the_rebase_time is not None
                        else None,
                        "schema_change": schema_change,
                        "migrations": step.migrations,
                        "validations": step.validations,
                    }
                    for position, (step, (direction, schema_change)) in enumerate(
                        zip(test_case.expected_steps, applied_changes, strict=True)
                    )
                )
            ),
            "final_validations": test_case.expected_final_validations,
        }

    async def test_query_returns_nothing_for_a_branch_with_no_rebase_application(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_rebases: SeededRebases
    ) -> None:
        application = await self._rebase_application(
            db=db,
            request_branch=seeded_rebases.default_branch,
            account_session=session_admin_scope_class,
            branch=BRANCH_NEVER_REBASED,
        )

        assert application is None

    async def test_query_returns_the_same_application_from_a_request_on_another_branch(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_rebases: SeededRebases
    ) -> None:
        from_the_default_branch, from_another_branch = [
            await self._rebase_application(
                db=db,
                request_branch=request_branch,
                account_session=session_admin_scope_class,
                branch=BRANCH_WITH_A_REFUSED_REBASE,
            )
            for request_branch in (seeded_rebases.default_branch, seeded_rebases.other_branch)
        ]

        assert from_another_branch is not None
        assert from_another_branch["id"] == seeded_rebases.application_ids[BRANCH_WITH_A_REFUSED_REBASE]
        assert from_another_branch == from_the_default_branch

    async def test_schema_change_of_the_default_branch_lists_neither_the_steps_nor_the_migrations_of_the_rebase_of_a_branch(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_rebases: SeededRebases
    ) -> None:
        (schema_change,) = history = await _applications_of_schema_changes(
            db=db, branch=seeded_rebases.default_branch, account_session=session_admin_scope_class
        )

        assert history == seeded_rebases.main_history_before_the_rebases
        assert schema_change["steps"]["count"] == 1
        assert [step["node"]["application"] for step in schema_change["steps"]["edges"]] == [
            {"id": seeded_rebases.main_change.application_id, "type": "LOAD"}
        ]
        assert [operation["node"]["migrations"]["count"] for operation in schema_change["operations"]["edges"]] == [1]

    async def test_schema_change_of_a_rebased_branch_lists_the_step_and_the_migrations_of_the_rebase_of_its_branch(
        self, db: InfrahubDatabase, session_admin_scope_class: AccountSession, seeded_rebases: SeededRebases
    ) -> None:
        (schema_change,) = await _applications_of_schema_changes(
            db=db,
            branch=await Branch.get_by_name(db=db, name=BRANCH_WITH_A_ROLLED_BACK_REBASE),
            account_session=session_admin_scope_class,
        )

        change = seeded_rebases.branch_changes[BRANCH_WITH_A_ROLLED_BACK_REBASE]
        assert schema_change["id"] == change.id
        assert schema_change["steps"]["count"] == 2
        assert [step["node"]["application"] for step in schema_change["steps"]["edges"]] == [
            {"id": change.application_id, "type": "LOAD"},
            {"id": seeded_rebases.application_ids[BRANCH_WITH_A_ROLLED_BACK_REBASE], "type": "REBASE"},
        ]
        (operation,) = schema_change["operations"]["edges"]
        assert operation["node"]["migrations"]["count"] == 1
        assert [edge["node"]["status"] for edge in operation["node"]["migrations"]["edges"]] == ["FAILED"]

    async def test_query_refuses_a_request_that_is_not_authenticated(
        self, db: InfrahubDatabase, seeded_rebases: SeededRebases
    ) -> None:
        result = await _run_graphql(
            db=db,
            branch=seeded_rebases.default_branch,
            account_session=AccountSession(authenticated=False, account_id="anonymous", auth_type=AuthType.NONE),
            query=REBASE_APPLICATION_QUERY,
            variables={"branch": BRANCH_WITH_A_REFUSED_REBASE},
        )

        assert result.errors
        assert [type(error.original_error) for error in result.errors] == [AuthorizationError]
        assert [error.message for error in result.errors] == ["Authentication is required to perform this operation"]
        assert result.data == {"InfrahubSchemaChangeRebaseApplication": None}


STAGED_BRANCH = "branch-with-a-staged-change"
RUNNING_IMPACT_BRANCH = "branch-with-a-running-impact"
FAILED_IMPACT_BRANCH = "branch-with-a-failed-impact"
INVALID_OPERATIONS_BRANCH = "branch-with-invalid-operations"
SCHEMA_ERROR_BRANCH = "branch-with-a-schema-error"
RENAMED_KIND_BRANCH = "branch-with-a-staged-kind-rename"
REBASED_BRANCH = "rebased-branch-with-a-staged-change"
RENAMED_TAG_KIND = "TestingLabel"
HIGHEST_APPLIED_VERSION = 7
IMPACT_TASK_ID = "5f0c1f6e-3a52-4f0b-9d0a-7f1c2b3a4d5e"
IMPACT_FAILURE = "The calculation failed while running the validations. The log of its task holds the details."
STAGED_SCHEMA_ERROR = "TestCar: Relationship 'owner' is referring an invalid peer 'TestPerson'"
NBR_STAGED_FAILING_TAGS = 3
NBR_TAGS_CHANGED_AFTER_THE_CALCULATION = 2
OPTIONAL_CONSTRAINT = "attribute.optional.update"
REGEX_CONSTRAINT = "attribute.regex.update"
STAGED_KIND_COUNTS = [
    {"kind": "ProfileTestingTag", "node_count": 3, "deleted_count": 3},
    {"kind": TAG_KIND, "node_count": 12, "deleted_count": 0},
]
VIEWER_OF_TAGS = "viewer-of-tags"
VIEWER_OF_ACCOUNTS = "viewer-of-accounts"

STAGED_IMPACT_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    count
    edges {
      node {
        id
        summary
        status
        version
        expected_version
        operations { count edges { node { position value } } }
        impact {
          id
          impact_type
          status
          calculated_at
          calculated_by
          task_id
          error
          out_of_date
          invalid_operations { position reason current_value }
          schema_error
          data_changed
          steps { count }
        }
      }
    }
  }
}
"""

APPLIED_SCHEMA_CHANGE_IMPACT_QUERY = """
query {
  InfrahubSchemaChange(status: [APPLIED], limit: 1) {
    edges {
      node {
        version
        expected_version
        impact { id }
        steps {
          edges {
            node {
              migrations {
                edges { node { migration_name status kind_counts { kind node_count deleted_count } } }
              }
            }
          }
        }
      }
    }
  }
}
"""

STAGED_OPERATION_MIGRATIONS_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges {
      node {
        operations {
          edges {
            node {
              position
              migrations {
                count
                edges { cause node { position migration_name status causes { position cause } } }
              }
            }
          }
        }
      }
    }
  }
}
"""

STAGED_IMPACT_CAUSES_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges {
      node {
        impact {
          steps {
            edges {
              node {
                migrations { edges { node { position causes { position cause } } } }
                validations { edges { node { position causes { position cause } } } }
              }
            }
          }
        }
      }
    }
  }
}
"""

EXPECTED_VERSION_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges { node { expected_version } }
  }
}
"""

DATA_CHANGED_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges { node { impact { data_changed } } }
  }
}
"""

OUT_OF_DATE_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges { node { impact { out_of_date } } }
  }
}
"""

STAGED_OUT_OF_DATE_QUERY = """
query {
  InfrahubSchemaChange(status: [STAGED]) {
    edges { node { id status impact { out_of_date } } }
  }
}
"""

STAGED_IMPACT_STEPS_QUERY = """
query($steps_limit: Int, $steps_offset: Int) {
  InfrahubSchemaChange(status: [STAGED]) {
    edges {
      node {
        impact {
          steps(limit: $steps_limit, offset: $steps_offset) {
            count
            edges {
              node {
                position
                direction
                status
                at
                summary
                error
                application { id }
                schema_change { id status version }
                left_out_operations { reason }
                migrations {
                  count
                  edges {
                    node {
                      position
                      migration_name
                      schema_kind
                      field_name
                      status
                      kind_counts { kind node_count deleted_count }
                      kind_counts_unknown_reason
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""

STAGED_IMPACT_VALIDATIONS_QUERY = """
query($constraint_name: String, $validations_limit: Int, $validations_offset: Int) {
  InfrahubSchemaChange(status: [STAGED]) {
    edges {
      node {
        impact {
          steps {
            edges {
              node {
                validations(
                  constraint_name: $constraint_name, limit: $validations_limit, offset: $validations_offset
                ) {
                  count
                  edges {
                    node {
                      position
                      constraint_name
                      schema_kind
                      field_name
                      result
                      failing_nodes {
                        total
                        count
                        hidden_count
                        edges { node { id kind display_label detail } }
                      }
                    }
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class SeededStagedChanges:
    """Six branches that each hold a staged schema change, of three operations on all but the last.

    The impact of the first branch is done: its step would fail, and holds three planned migrations of tags and three
    validations, the first of which failed on three tags that only the branch holds. The operation at position 0
    states the first migration and validation and derives the second migration; the one at position 1 states the
    second migration and derives the second validation; no operation caused the last migration or validation. That
    branch also holds one
    applied schema change, whose migration ran. Two tags were created on the branch after the calculation, and one
    on the default branch. The impacts of the next four branches are running, failed, done with invalid operations,
    and done with a schema error. The staged schema change of the last branch renames the tag kind: its impact is done
    with one validation that names the new kind, and two tags were created on the branch after the calculation.
    """

    branches: dict[str, Branch]
    sessions: dict[str, AccountSession]
    staged: dict[str, StagedSchemaChange]
    calculated_at: dict[str, Timestamp]
    """The `calculated_at` of the impact of each branch, by the name of the branch."""

    failing_tag_ids: list[str]


@dataclass(frozen=True)
class ImpactWithoutStepCase:
    name: str
    branch: str
    expected: dict[str, Any]


def _impact_without_step(**values: Any) -> dict[str, Any]:
    return {
        "impact_type": "STAGED",
        "calculated_by": STAGING_USER_ID,
        "task_id": None,
        "error": None,
        "invalid_operations": [],
        "schema_error": None,
        "steps": {"count": 0},
        **values,
    }


IMPACT_WITHOUT_STEP_CASES: list[ImpactWithoutStepCase] = [
    ImpactWithoutStepCase(
        name="running",
        branch=RUNNING_IMPACT_BRANCH,
        expected=_impact_without_step(status="RUNNING", task_id=IMPACT_TASK_ID, out_of_date=None, data_changed=None),
    ),
    ImpactWithoutStepCase(
        name="failed",
        branch=FAILED_IMPACT_BRANCH,
        expected=_impact_without_step(status="FAILED", error=IMPACT_FAILURE, out_of_date=None, data_changed=None),
    ),
    ImpactWithoutStepCase(
        name="invalid_operations",
        branch=INVALID_OPERATIONS_BRANCH,
        expected=_impact_without_step(
            status="DONE",
            out_of_date=False,
            data_changed=False,
            invalid_operations=[
                {"position": 0, "reason": "VALUE_CHANGED", "current_value": "S/N"},
                {"position": 1, "reason": "ELEMENT_EXISTS", "current_value": {"name": "color", "kind": "Text"}},
                {"position": 2, "reason": "ELEMENT_REMOVED", "current_value": None},
            ],
        ),
    ),
    ImpactWithoutStepCase(
        name="schema_error",
        branch=SCHEMA_ERROR_BRANCH,
        expected=_impact_without_step(
            status="DONE", out_of_date=False, data_changed=False, schema_error=STAGED_SCHEMA_ERROR
        ),
    ),
]


@dataclass(frozen=True)
class StagedFailingNodeCase:
    name: str
    viewer: str
    nbr_viewable: int


STAGED_FAILING_NODE_CASES: list[StagedFailingNodeCase] = [
    StagedFailingNodeCase(name="view_permission_on_every_branch", viewer=VIEWER_OF_TAGS, nbr_viewable=3),
    StagedFailingNodeCase(
        name="view_permission_on_the_default_branch_only", viewer=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH, nbr_viewable=0
    ),
    StagedFailingNodeCase(name="no_view_permission_on_the_kind", viewer=VIEWER_OF_ACCOUNTS, nbr_viewable=0),
]


class TestStagedSchemaChangeQuery:
    @pytest.fixture(scope="class")
    async def seeded_staged_changes(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        default_permission_backend_scope_class: None,
        session_admin_scope_class: AccountSession,
    ) -> SeededStagedChanges:
        default_branch = default_branch_scope_class
        await load_schema(db=db, schema=SchemaRoot(nodes=[TAG]))
        sessions = {
            ADMIN: session_admin_scope_class,
            VIEWER_OF_TAGS: await create_viewer(
                db=db, name=VIEWER_OF_TAGS, viewable=[("Testing", "Tag", PermissionDecision.ALLOW_ALL)]
            ),
            VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH: await create_viewer(
                db=db,
                name=VIEWER_OF_TAGS_ON_THE_DEFAULT_BRANCH,
                viewable=[("Testing", "Tag", PermissionDecision.ALLOW_DEFAULT)],
            ),
            VIEWER_OF_ACCOUNTS: await create_viewer(
                db=db, name=VIEWER_OF_ACCOUNTS, viewable=[("Core", "Account", PermissionDecision.ALLOW_ALL)]
            ),
        }
        branches = {
            name: await create_branch(branch_name=name, db=db)
            for name in (
                STAGED_BRANCH,
                RUNNING_IMPACT_BRANCH,
                FAILED_IMPACT_BRANCH,
                INVALID_OPERATIONS_BRANCH,
                SCHEMA_ERROR_BRANCH,
            )
        }
        staged_branch = branches[STAGED_BRANCH]
        await seed_schema_change_history(
            db=db,
            branches=[
                BranchHistorySeed(
                    branch=STAGED_BRANCH,
                    changes=[SchemaChangeStatus.APPLIED],
                    first_version=HIGHEST_APPLIED_VERSION,
                    migrations=[
                        MigrationSeed(
                            migration=attribute_migration(kind=TAG_KIND),
                            status=SchemaChangeMigrationStatus.APPLIED,
                            nbr_migrations_executed=1,
                        )
                    ],
                )
            ],
        )
        failing_tags = [
            await create_named_node(db=db, branch=staged_branch, kind=TAG_KIND, name=f"staged-tag-{index}")
            for index in range(NBR_STAGED_FAILING_TAGS)
        ]

        repository = build_schema_change_repository(db=db)
        impacts = build_schema_change_impact_repository(db=db)
        operations = build_seeded_operations(nbr_operations=NBR_OPERATIONS)
        staged_at = Timestamp()

        async def stage(branch_name: str, operations: list[SchemaOperation], at: Timestamp) -> StagedSchemaChange:
            staged_change = await repository.stage_schema_change(
                branch=branch_name, operations=operations, at=at, user_id=STAGING_USER_ID
            )
            assert staged_change is not None
            return staged_change

        staged = {name: await stage(branch_name=name, operations=operations, at=staged_at) for name in branches}

        def facts_of(branch: Branch) -> ImpactCalculationFacts:
            return ImpactCalculationFacts(
                calculated_at=Timestamp(),
                branched_from=Timestamp(branch.get_branched_from()),
                schema_hash=branch.active_schema_hash.main,
            )

        staged_facts = facts_of(staged_branch)
        assert await impacts.set_impact_task_id(impact_id=staged[STAGED_BRANCH].impact_id, task_id=IMPACT_TASK_ID)
        assert await impacts.complete_impact(
            impact_id=staged[STAGED_BRANCH].impact_id,
            built=BuiltImpact(
                steps=(
                    BuiltImpactStep(
                        step=build_direct_planned_step(
                            schema_change_id=staged[STAGED_BRANCH].schema_change_id, operations=operations
                        ),
                        status=SchemaChangeStepStatus.WOULD_FAIL,
                        migrations=(
                            PlannedMigration(
                                migration=attribute_migration(kind=TAG_KIND, causes=[stated_cause(position=0)]),
                                kind_counts=(
                                    MigrationKindCount(kind="ProfileTestingTag", node_count=3, deleted_count=3),
                                    MigrationKindCount(kind=TAG_KIND, node_count=12, deleted_count=0),
                                ),
                            ),
                            PlannedMigration(
                                migration=attribute_migration(
                                    migration_name="attribute.kind.update",
                                    kind=TAG_KIND,
                                    field_name="name",
                                    causes=[derived_cause(position=0), stated_cause(position=1)],
                                ),
                                kind_counts=None,
                                kind_counts_unknown_reason=SchemaChangeMigrationCountUnknownReason.ATTRIBUTE_RENAMED,
                            ),
                            PlannedMigration(
                                migration=attribute_migration(
                                    migration_name="node.attribute.remove", kind=TAG_KIND, field_name="label"
                                ),
                                kind_counts=(),
                            ),
                        ),
                        validations=(
                            _attribute_outcome(
                                constraint_name=OPTIONAL_CONSTRAINT,
                                schema_kind=TAG_KIND,
                                field_name="description",
                                property_name="optional",
                                result=SchemaChangeValidationResult.FAILED,
                                total=NBR_STAGED_FAILING_TAGS,
                                failing_nodes=[
                                    (tag.id, f"staged-tag-{index} has no description")
                                    for index, tag in enumerate(failing_tags)
                                ],
                                causes=[stated_cause(position=0)],
                            ),
                            _attribute_outcome(
                                constraint_name=REGEX_CONSTRAINT,
                                schema_kind=STICKER_KIND,
                                field_name="name",
                                property_name="regex",
                                causes=[derived_cause(position=1)],
                            ),
                            _attribute_outcome(
                                constraint_name=OPTIONAL_CONSTRAINT,
                                schema_kind=TAG_KIND,
                                field_name="name",
                                property_name="optional",
                            ),
                        ),
                    ),
                ),
            ),
            facts=staged_facts,
            invalid_operations=(),
            schema_error=None,
        )
        for index in range(NBR_TAGS_CHANGED_AFTER_THE_CALCULATION):
            await create_named_node(db=db, branch=staged_branch, kind=TAG_KIND, name=f"tag-after-{index}")
        await create_named_node(db=db, branch=default_branch, kind=TAG_KIND, name="tag-of-the-default-branch")

        assert await impacts.set_impact_task_id(
            impact_id=staged[RUNNING_IMPACT_BRANCH].impact_id, task_id=IMPACT_TASK_ID
        )
        assert await impacts.fail_impact(impact_id=staged[FAILED_IMPACT_BRANCH].impact_id, error=IMPACT_FAILURE)
        invalid_operations_facts = facts_of(branches[INVALID_OPERATIONS_BRANCH])
        schema_error_facts = facts_of(branches[SCHEMA_ERROR_BRANCH])
        assert await impacts.complete_impact(
            impact_id=staged[INVALID_OPERATIONS_BRANCH].impact_id,
            built=None,
            facts=invalid_operations_facts,
            invalid_operations=[
                StagedOperationProblem(
                    position=0, reason=SchemaChangeInvalidOperationReason.VALUE_CHANGED, current_value="S/N"
                ),
                StagedOperationProblem(
                    position=1,
                    reason=SchemaChangeInvalidOperationReason.ELEMENT_EXISTS,
                    current_value={"name": "color", "kind": "Text"},
                ),
                StagedOperationProblem(
                    position=2, reason=SchemaChangeInvalidOperationReason.ELEMENT_REMOVED, current_value=None
                ),
            ],
            schema_error=None,
        )
        assert await impacts.complete_impact(
            impact_id=staged[SCHEMA_ERROR_BRANCH].impact_id,
            built=None,
            facts=schema_error_facts,
            invalid_operations=(),
            schema_error=STAGED_SCHEMA_ERROR,
        )

        renamed_kind_branch = await create_branch(branch_name=RENAMED_KIND_BRANCH, db=db)
        branches[RENAMED_KIND_BRANCH] = renamed_kind_branch
        rename_operations = [
            SchemaOperation(
                operation_type=SchemaOperationType.NODE_RENAME,
                kind=TAG_KIND,
                value={"name": "Label", "namespace": "Testing"},
            )
        ]
        staged[RENAMED_KIND_BRANCH] = await stage(
            branch_name=RENAMED_KIND_BRANCH, operations=rename_operations, at=Timestamp()
        )
        renamed_kind_facts = facts_of(renamed_kind_branch)
        assert await impacts.complete_impact(
            impact_id=staged[RENAMED_KIND_BRANCH].impact_id,
            built=BuiltImpact(
                steps=(
                    BuiltImpactStep(
                        step=build_direct_planned_step(
                            schema_change_id=staged[RENAMED_KIND_BRANCH].schema_change_id,
                            operations=rename_operations,
                        ),
                        status=SchemaChangeStepStatus.PASSES,
                        migrations=(),
                        validations=(
                            _attribute_outcome(
                                constraint_name=OPTIONAL_CONSTRAINT,
                                schema_kind=RENAMED_TAG_KIND,
                                field_name="name",
                                property_name="optional",
                            ),
                        ),
                    ),
                ),
            ),
            facts=renamed_kind_facts,
            invalid_operations=(),
            schema_error=None,
        )
        for index in range(NBR_TAGS_CHANGED_AFTER_THE_CALCULATION):
            await create_named_node(db=db, branch=renamed_kind_branch, kind=TAG_KIND, name=f"renamed-tag-{index}")

        return SeededStagedChanges(
            branches=branches,
            sessions=sessions,
            staged=staged,
            calculated_at={
                STAGED_BRANCH: staged_facts.calculated_at,
                RUNNING_IMPACT_BRANCH: staged_at,
                FAILED_IMPACT_BRANCH: staged_at,
                INVALID_OPERATIONS_BRANCH: invalid_operations_facts.calculated_at,
                SCHEMA_ERROR_BRANCH: schema_error_facts.calculated_at,
                RENAMED_KIND_BRANCH: renamed_kind_facts.calculated_at,
            },
            failing_tag_ids=[tag.id for tag in failing_tags],
        )

    async def _staged_node(
        self,
        db: InfrahubDatabase,
        seeded: SeededStagedChanges,
        query: str,
        branch: str = STAGED_BRANCH,
        viewer: str = ADMIN,
        variables: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        result = await _run_graphql(
            db=db,
            branch=seeded.branches[branch],
            account_session=seeded.sessions[viewer],
            query=query,
            variables=variables,
        )
        assert result.errors is None, f"GraphQL errors: {result.errors}"
        assert result.data
        (edge,) = result.data["InfrahubSchemaChange"]["edges"]
        return edge["node"]

    async def test_staged_schema_change_of_the_branch_of_the_request_returns_its_operations_and_its_impact(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        seeded = seeded_staged_changes

        result = await _run_graphql(
            db=db,
            branch=seeded.branches[STAGED_BRANCH],
            account_session=seeded.sessions[ADMIN],
            query=STAGED_IMPACT_QUERY,
        )

        assert result.errors is None, f"GraphQL errors: {result.errors}"
        assert result.data
        (edge,) = result.data["InfrahubSchemaChange"]["edges"]
        calculated_at = edge["node"]["impact"].pop("calculated_at")
        assert Timestamp(calculated_at) == seeded.calculated_at[STAGED_BRANCH]
        assert result.data == {
            "InfrahubSchemaChange": {
                "count": 1,
                "edges": [
                    {
                        "node": {
                            "id": seeded.staged[STAGED_BRANCH].schema_change_id,
                            "summary": MAIN_SUMMARY,
                            "status": "STAGED",
                            "version": None,
                            "expected_version": HIGHEST_APPLIED_VERSION + 1,
                            "operations": {
                                "count": NBR_OPERATIONS,
                                "edges": [
                                    {"node": {"position": position, "value": f"Color {position}"}}
                                    for position in range(NBR_OPERATIONS)
                                ],
                            },
                            "impact": {
                                "id": seeded.staged[STAGED_BRANCH].impact_id,
                                "impact_type": "STAGED",
                                "status": "DONE",
                                "calculated_by": STAGING_USER_ID,
                                "task_id": IMPACT_TASK_ID,
                                "error": None,
                                "out_of_date": False,
                                "invalid_operations": [],
                                "schema_error": None,
                                "data_changed": True,
                                "steps": {"count": 1},
                            },
                        }
                    }
                ],
            }
        }

    async def test_applied_schema_change_has_no_impact_and_no_expected_version_and_its_migration_has_no_kind_count(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        result = await _run_graphql(
            db=db,
            branch=seeded_staged_changes.branches[STAGED_BRANCH],
            account_session=seeded_staged_changes.sessions[ADMIN],
            query=APPLIED_SCHEMA_CHANGE_IMPACT_QUERY,
        )

        assert result.errors is None, f"GraphQL errors: {result.errors}"
        assert result.data == {
            "InfrahubSchemaChange": {
                "edges": [
                    {
                        "node": {
                            "version": HIGHEST_APPLIED_VERSION,
                            "expected_version": None,
                            "impact": None,
                            "steps": {
                                "edges": [
                                    {
                                        "node": {
                                            "migrations": {
                                                "edges": [
                                                    {
                                                        "node": {
                                                            "migration_name": "node.attribute.add",
                                                            "status": "APPLIED",
                                                            "kind_counts": [],
                                                        }
                                                    }
                                                ]
                                            }
                                        }
                                    }
                                ]
                            },
                        }
                    }
                ]
            }
        }

    async def test_step_of_an_impact_has_no_application_and_returns_its_planned_migrations_with_their_kind_counts_or_the_reason_they_are_not_known(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        seeded = seeded_staged_changes

        node = await self._staged_node(db=db, seeded=seeded, query=STAGED_IMPACT_STEPS_QUERY)

        assert node["impact"]["steps"] == {
            "count": 1,
            "edges": [
                {
                    "node": {
                        "position": 0,
                        "direction": "DIRECT",
                        "status": "WOULD_FAIL",
                        "at": None,
                        "summary": MAIN_SUMMARY,
                        "error": None,
                        "application": None,
                        "schema_change": {
                            "id": seeded.staged[STAGED_BRANCH].schema_change_id,
                            "status": "STAGED",
                            "version": None,
                        },
                        "left_out_operations": [],
                        "migrations": {
                            "count": 3,
                            "edges": [
                                {
                                    "node": {
                                        "position": 0,
                                        "migration_name": "node.attribute.add",
                                        "schema_kind": TAG_KIND,
                                        "field_name": "color",
                                        "status": "PLANNED",
                                        "kind_counts": STAGED_KIND_COUNTS,
                                        "kind_counts_unknown_reason": None,
                                    }
                                },
                                {
                                    "node": {
                                        "position": 1,
                                        "migration_name": "attribute.kind.update",
                                        "schema_kind": TAG_KIND,
                                        "field_name": "name",
                                        "status": "PLANNED",
                                        "kind_counts": None,
                                        "kind_counts_unknown_reason": "ATTRIBUTE_RENAMED",
                                    }
                                },
                                {
                                    "node": {
                                        "position": 2,
                                        "migration_name": "node.attribute.remove",
                                        "schema_kind": TAG_KIND,
                                        "field_name": "label",
                                        "status": "PLANNED",
                                        "kind_counts": [],
                                        "kind_counts_unknown_reason": None,
                                    }
                                },
                            ],
                        },
                    }
                }
            ],
        }

    async def test_migrations_of_each_operation_of_a_staged_schema_change_are_the_planned_migrations_of_its_impact(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        node = await self._staged_node(db=db, seeded=seeded_staged_changes, query=STAGED_OPERATION_MIGRATIONS_QUERY)

        color_addition = {
            "position": 0,
            "migration_name": "node.attribute.add",
            "status": "PLANNED",
            "causes": [{"position": 0, "cause": "STATED"}],
        }
        name_kind_update = {
            "position": 1,
            "migration_name": "attribute.kind.update",
            "status": "PLANNED",
            "causes": [{"position": 0, "cause": "DERIVED"}, {"position": 1, "cause": "STATED"}],
        }
        assert node["operations"]["edges"] == [
            {
                "node": {
                    "position": 0,
                    "migrations": {
                        "count": 2,
                        "edges": [
                            {"cause": "STATED", "node": color_addition},
                            {"cause": "DERIVED", "node": name_kind_update},
                        ],
                    },
                }
            },
            {
                "node": {
                    "position": 1,
                    "migrations": {"count": 1, "edges": [{"cause": "STATED", "node": name_kind_update}]},
                }
            },
            {"node": {"position": 2, "migrations": {"count": 0, "edges": []}}},
        ]

    async def test_causes_of_the_migrations_and_validations_of_an_impact_come_with_their_pages(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        counting_db = CountingInfrahubDatabase.from_db(db=db)
        await self._staged_node(
            db=counting_db,
            seeded=seeded_staged_changes,
            query=STAGED_IMPACT_CAUSES_QUERY.replace("causes { position cause }", ""),
        )
        queries_without_causes = dict(counting_db.query_counts)
        counting_db.reset_counts()

        node = await self._staged_node(db=counting_db, seeded=seeded_staged_changes, query=STAGED_IMPACT_CAUSES_QUERY)

        (step,) = node["impact"]["steps"]["edges"]
        assert step["node"] == {
            "migrations": {
                "edges": [
                    {"node": {"position": 0, "causes": [{"position": 0, "cause": "STATED"}]}},
                    {
                        "node": {
                            "position": 1,
                            "causes": [{"position": 0, "cause": "DERIVED"}, {"position": 1, "cause": "STATED"}],
                        }
                    },
                    {"node": {"position": 2, "causes": []}},
                ]
            },
            "validations": {
                "edges": [
                    {"node": {"position": 0, "causes": [{"position": 0, "cause": "STATED"}]}},
                    {"node": {"position": 1, "causes": [{"position": 1, "cause": "DERIVED"}]}},
                    {"node": {"position": 2, "causes": []}},
                ]
            },
        }
        assert dict(counting_db.query_counts) == queries_without_causes

    async def test_aliases_of_a_staged_migration_page_select_counts_records_and_causes_independently(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        node = await self._staged_node(
            db=db,
            seeded=seeded_staged_changes,
            query="""
              {
                InfrahubSchemaChange(status: [STAGED]) {
                  edges { node { impact { steps { edges { node {
                    summary: migrations(offset: 1, limit: 1) { count }
                    page: migrations(offset: 1, limit: 1) { edges { node { position } } }
                    detail: migrations(offset: 1, limit: 1) { ...Causes }
                  } } } } } }
                }
              }
              fragment Causes on InfrahubSchemaChangeMigrations {
                edges { node { sources: causes { position } } }
              }
            """,
        )
        (step,) = node["impact"]["steps"]["edges"]
        assert step["node"] == {
            "summary": {"count": 3},
            "page": {"edges": [{"node": {"position": 1}}]},
            "detail": {"edges": [{"node": {"sources": [{"position": 0}, {"position": 1}]}}]},
        }

    async def test_steps_of_an_impact_come_in_pages_with_their_count(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        node = await self._staged_node(
            db=db,
            seeded=seeded_staged_changes,
            query=STAGED_IMPACT_STEPS_QUERY,
            variables={"steps_limit": 1, "steps_offset": 1},
        )

        assert node["impact"]["steps"] == {"count": 1, "edges": []}

    async def test_validations_of_one_constraint_come_in_pages_with_the_count_of_that_constraint(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        node = await self._staged_node(
            db=db,
            seeded=seeded_staged_changes,
            query=STAGED_IMPACT_VALIDATIONS_QUERY,
            variables={"constraint_name": OPTIONAL_CONSTRAINT, "validations_limit": 1, "validations_offset": 1},
        )

        (step,) = node["impact"]["steps"]["edges"]
        assert step["node"]["validations"] == {
            "count": 2,
            "edges": [
                {
                    "node": {
                        "position": 2,
                        "constraint_name": OPTIONAL_CONSTRAINT,
                        "schema_kind": TAG_KIND,
                        "field_name": "name",
                        "result": "PASSED",
                        "failing_nodes": {"total": 0, "count": 0, "hidden_count": 0, "edges": []},
                    }
                }
            ],
        }

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in STAGED_FAILING_NODE_CASES])
    async def test_failing_nodes_of_a_staged_impact_are_named_to_a_viewer_who_can_view_their_kind_on_the_branch(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges, case: StagedFailingNodeCase
    ) -> None:
        seeded = seeded_staged_changes

        node = await self._staged_node(db=db, seeded=seeded, query=STAGED_IMPACT_VALIDATIONS_QUERY, viewer=case.viewer)

        (step,) = node["impact"]["steps"]["edges"]
        validations = step["node"]["validations"]
        assert [(edge["node"]["constraint_name"], edge["node"]["schema_kind"]) for edge in validations["edges"]] == [
            (OPTIONAL_CONSTRAINT, TAG_KIND),
            (REGEX_CONSTRAINT, STICKER_KIND),
            (OPTIONAL_CONSTRAINT, TAG_KIND),
        ]
        assert validations["edges"][0]["node"]["failing_nodes"] == {
            "total": NBR_STAGED_FAILING_TAGS,
            "count": case.nbr_viewable,
            "hidden_count": NBR_STAGED_FAILING_TAGS - case.nbr_viewable,
            "edges": [
                {
                    "node": {
                        "id": seeded.failing_tag_ids[index],
                        "kind": TAG_KIND,
                        "display_label": f"staged-tag-{index}",
                        "detail": f"staged-tag-{index} has no description",
                    }
                }
                for index in range(case.nbr_viewable)
            ],
        }

    async def test_stage_tracks_the_running_staged_calculation(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        seeded = seeded_staged_changes
        query = "{ InfrahubSchemaChange(status: [STAGED]) { edges { node { impact { status stage } } } } }"
        waiting = await self._staged_node(db=db, seeded=seeded, query=query, branch=RUNNING_IMPACT_BRANCH)
        assert waiting == {"impact": {"status": "WAITING", "stage": None}}

        assert await build_schema_change_impact_repository(db=db).set_impact_stage(
            impact_id=seeded.staged[RUNNING_IMPACT_BRANCH].impact_id, stage="Counting the migrations"
        )
        running = await self._staged_node(db=db, seeded=seeded, query=query, branch=RUNNING_IMPACT_BRANCH)
        assert running == {"impact": {"status": "RUNNING", "stage": "Counting the migrations"}}
        completed = await self._staged_node(db=db, seeded=seeded, query=query, branch=STAGED_BRANCH)
        assert completed == {"impact": {"status": "DONE", "stage": None}}

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in IMPACT_WITHOUT_STEP_CASES])
    async def test_impact_that_is_not_calculated_or_whose_schema_change_is_invalid_has_no_step(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges, case: ImpactWithoutStepCase
    ) -> None:
        seeded = seeded_staged_changes

        node = await self._staged_node(db=db, seeded=seeded, query=STAGED_IMPACT_QUERY, branch=case.branch)

        assert node["id"] == seeded.staged[case.branch].schema_change_id
        assert {**node["impact"], "calculated_at": Timestamp(node["impact"]["calculated_at"])} == {
            "id": seeded.staged[case.branch].impact_id,
            "calculated_at": seeded.calculated_at[case.branch],
            **case.expected,
        }

    async def test_data_changed_of_a_kind_that_the_staged_change_renames_reads_the_nodes_of_its_name_on_the_branch(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        node = await self._staged_node(
            db=db, seeded=seeded_staged_changes, query=DATA_CHANGED_QUERY, branch=RENAMED_KIND_BRANCH
        )

        assert node == {"impact": {"data_changed": True}}

    @pytest.fixture
    def anonymous_access_allowed(self) -> Iterator[None]:
        original = config.SETTINGS.main.allow_anonymous_access
        config.SETTINGS.main.allow_anonymous_access = True
        yield
        config.SETTINGS.main.allow_anonymous_access = original

    async def test_staged_query_refuses_an_anonymous_session_when_anonymous_access_is_allowed(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges, anonymous_access_allowed: None
    ) -> None:
        result = await _run_graphql(
            db=db,
            branch=seeded_staged_changes.branches[STAGED_BRANCH],
            account_session=AccountSession(authenticated=False, account_id="anonymous", auth_type=AuthType.NONE),
            query=STAGED_IMPACT_QUERY,
        )

        assert result.errors
        assert [error.message for error in result.errors] == ["Authentication is required to perform this operation"]
        assert result.data is None

    async def test_expected_version_follows_the_highest_applied_version_of_the_branch_when_it_is_read(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        seeded = seeded_staged_changes
        before = await self._staged_node(db=db, seeded=seeded, query=EXPECTED_VERSION_QUERY)

        await store_applied_schema_change(
            repository=build_schema_change_repository(db=db),
            branch=STAGED_BRANCH,
            operations=build_seeded_operations(nbr_operations=1),
            version=HIGHEST_APPLIED_VERSION + 1,
        )
        after = await self._staged_node(db=db, seeded=seeded, query=EXPECTED_VERSION_QUERY)

        assert before == {"expected_version": HIGHEST_APPLIED_VERSION + 1}
        assert after == {"expected_version": HIGHEST_APPLIED_VERSION + 2}

    async def test_impact_is_out_of_date_after_the_schema_hash_or_the_branched_from_of_its_branch_changes(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        seeded = seeded_staged_changes
        stored_branch = await Branch.get_by_name(db=db, name=STAGED_BRANCH)
        calculated_hash = stored_branch.active_schema_hash.main
        after_the_calculation = await self._staged_node(db=db, seeded=seeded, query=OUT_OF_DATE_QUERY)

        stored_branch.active_schema_hash.main = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
        await stored_branch.save(db=db)
        after_a_schema_change = await self._staged_node(db=db, seeded=seeded, query=OUT_OF_DATE_QUERY)

        stored_branch.active_schema_hash.main = calculated_hash
        await stored_branch.save(db=db)
        after_the_hash_is_back = await self._staged_node(db=db, seeded=seeded, query=OUT_OF_DATE_QUERY)

        stored_branch.branched_from = Timestamp().to_string()
        await stored_branch.save(db=db)
        after_a_rebase = await self._staged_node(db=db, seeded=seeded, query=OUT_OF_DATE_QUERY)

        assert after_the_calculation == {"impact": {"out_of_date": False}}
        assert after_a_schema_change == {"impact": {"out_of_date": True}}
        assert after_the_hash_is_back == {"impact": {"out_of_date": False}}
        assert after_a_rebase == {"impact": {"out_of_date": True}}

    async def test_expected_version_of_a_branch_without_an_applied_change_follows_its_stored_branched_from(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        seeded = seeded_staged_changes
        default_branch_version = 4
        await store_applied_schema_change(
            repository=build_schema_change_repository(db=db),
            branch=registry.default_branch,
            operations=build_seeded_operations(nbr_operations=1),
            version=default_branch_version,
        )
        before_the_rebase = await self._staged_node(
            db=db, seeded=seeded, query=EXPECTED_VERSION_QUERY, branch=FAILED_IMPACT_BRANCH
        )

        stored_branch = await Branch.get_by_name(db=db, name=FAILED_IMPACT_BRANCH)
        stored_branch.branched_from = Timestamp().to_string()
        await stored_branch.save(db=db)
        after_the_rebase = await self._staged_node(
            db=db, seeded=seeded, query=EXPECTED_VERSION_QUERY, branch=FAILED_IMPACT_BRANCH
        )

        assert seeded.branches[FAILED_IMPACT_BRANCH].branched_from != stored_branch.branched_from
        assert before_the_rebase == {"expected_version": 1}
        assert after_the_rebase == {"expected_version": default_branch_version + 1}

    async def test_rebase_keeps_the_staged_schema_change_of_the_branch_and_sets_its_impact_out_of_date(
        self, db: InfrahubDatabase, seeded_staged_changes: SeededStagedChanges
    ) -> None:
        branch = await create_branch(branch_name=REBASED_BRANCH, db=db)
        operations = build_seeded_operations(nbr_operations=NBR_OPERATIONS)
        staged = await build_schema_change_repository(db=db).stage_schema_change(
            branch=REBASED_BRANCH, operations=operations, at=Timestamp(), user_id=STAGING_USER_ID
        )
        assert await build_schema_change_impact_repository(db=db).complete_impact(
            impact_id=staged.impact_id,
            built=build_built_impact(
                schema_change_id=staged.schema_change_id, operations=operations, failing_node_ids=[]
            ),
            facts=ImpactCalculationFacts(
                calculated_at=Timestamp(),
                branched_from=Timestamp(branch.get_branched_from()),
                schema_hash=branch.active_schema_hash.main,
            ),
            invalid_operations=(),
            schema_error=None,
        )
        session = seeded_staged_changes.sessions[ADMIN]
        before = await _run_graphql(db=db, branch=branch, account_session=session, query=STAGED_OUT_OF_DATE_QUERY)

        await rebase_branch_graph(db=db, branch=branch)
        after = await _run_graphql(db=db, branch=branch, account_session=session, query=STAGED_OUT_OF_DATE_QUERY)

        assert (before.errors, after.errors) == (None, None)
        assert before.data == {
            "InfrahubSchemaChange": {
                "edges": [
                    {"node": {"id": staged.schema_change_id, "status": "STAGED", "impact": {"out_of_date": False}}}
                ]
            }
        }
        assert after.data == {
            "InfrahubSchemaChange": {
                "edges": [
                    {"node": {"id": staged.schema_change_id, "status": "STAGED", "impact": {"out_of_date": True}}}
                ]
            }
        }

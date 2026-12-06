from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_MIGRATIONS_DEFAULT_LIMIT
from infrahub.core.schema_change.enums import SchemaChangeMigrationStatus, SchemaChangeStatus
from infrahub.core.schema_change.factory import build_schema_change_history_reader
from infrahub.core.schema_change.history_reader import SchemaOperationMigrationPageQuery
from infrahub.core.timestamp import Timestamp
from infrahub.graphql.initialization import prepare_graphql_params
from tests.component.core.schema_change.helpers import StepSeed, seed_application_with_steps
from tests.helpers.db_query_counter import CountingInfrahubDatabase
from tests.helpers.graphql import graphql
from tests.helpers.schema_change import (
    SEEDED_FAILURE_ERROR,
    BranchHistorySeed,
    MigrationSeed,
    SeededSchemaChangeHistory,
    attribute_migration,
    derived_cause,
    seed_schema_change_history,
    stated_cause,
)

if TYPE_CHECKING:
    from graphql import ExecutionResult

    from infrahub.auth.session import AccountSession
    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChange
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
    '"section": "attributes", "element_name": "color", "property_name": "label", "value": "\\"Color 0\\"", '
    '"previous_value": "null"}, "reason": "already_exists_on_default_branch"}, '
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

APPLICATIONS_QUERY = """
query(
  $limit: Int
  $applications_limit: Int
  $applications_offset: Int
  $steps_limit: Int
  $steps_offset: Int
  $migrations_limit: Int
  $migrations_offset: Int
) {
  InfrahubSchemaChange(limit: $limit) {
    edges {
      node {
        id
        applications(limit: $applications_limit, offset: $applications_offset) {
          count
          edges {
            node {
              id
              type
              status
              branch
              source_branch
              branched_from
              at
              error
              created_at
              updated_at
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
    }
  }
}
"""

STEP_DETAILS_QUERY = """
query {
  InfrahubSchemaChange {
    edges {
      node {
        applications {
          edges {
            node {
              id
              steps {
                edges {
                  node {
                    position
                    source_schema_change_id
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
"""

APPLICATION_MIGRATIONS_QUERY = """
query {
  InfrahubSchemaChange(limit: 1) {
    edges { node { applications { edges { node { migrations { count } } } } } }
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
        applications(limit: 2) {
          count
          edges {
            node {
              status
              steps(limit: 1) {
                count
                edges { node { status migrations(limit: 1) { count edges { node { status errors } } } } }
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
        name="applications_limit_below_1",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="applications_limit_above_maximum",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 51},
        expected_error="limit must be <= 50",
    ),
    RefusedPageCase(
        name="applications_offset_below_0",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="steps_limit_below_1",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 1, "steps_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="steps_limit_above_maximum",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 1, "steps_limit": 51},
        expected_error="limit must be <= 50",
    ),
    RefusedPageCase(
        name="steps_offset_below_0",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 1, "steps_offset": -1},
        expected_error="offset must be >= 0",
    ),
    RefusedPageCase(
        name="migrations_limit_below_1",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 1, "migrations_limit": 0},
        expected_error="limit must be >= 1",
    ),
    RefusedPageCase(
        name="migrations_limit_above_maximum",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 1, "migrations_limit": 501},
        expected_error="limit must be <= 500",
    ),
    RefusedPageCase(
        name="migrations_offset_below_0",
        query=APPLICATIONS_QUERY,
        variables={"limit": 1, "applications_limit": 1, "migrations_offset": -1},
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
    """For each schema change of main, its number of applications and, for each application on the page, its
    name, its number of migration records and the positions of the migration records on the page."""


NESTED_PAGE_CASES: list[NestedPageCase] = [
    NestedPageCase(
        name="second_application_of_each_schema_change",
        variables={"applications_limit": 1, "applications_offset": 1},
        expected={"applied_1": (3, [("later_1", 0, [])]), "failed": (1, []), "applied_2": (1, [])},
    ),
    NestedPageCase(
        name="applications_past_the_end",
        variables={"applications_offset": 3},
        expected={"applied_1": (3, []), "failed": (1, []), "applied_2": (1, [])},
    ),
    NestedPageCase(
        name="second_migration_record_of_each_first_application",
        variables={"applications_limit": 1, "migrations_limit": 1, "migrations_offset": 1},
        expected={
            "applied_1": (3, [("applied_1", 2, [1])]),
            "failed": (1, [("failed", 2, [1])]),
            "applied_2": (1, [("applied_2", 2, [1])]),
        },
    ),
    NestedPageCase(
        name="migration_records_past_the_end",
        variables={"applications_limit": 2, "migrations_offset": 2},
        expected={
            "applied_1": (3, [("applied_1", 2, []), ("later_1", 0, [])]),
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
    later_applications: list[LaterApplication]
    """Two more applications of the first schema change of main, in the order of their `at`.

    The first is the merge of the branch with changes, whose second step is skipped and has no schema change. The
    second is a rebase of the branch without change that is running, whose only step is waiting.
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
    rebase_at = first_main_change.at.add(minutes=2)
    rebase = await seed_application_with_steps(
        db=db,
        branch=BRANCH_WITHOUT_CHANGE,
        application_type="rebase",
        status="running",
        at=rebase_at,
        branched_from=first_main_change.at,
        steps=[
            StepSeed(
                direction="default_on_branch",
                status="waiting",
                schema_change_id=first_main_change.id,
                summary=MAIN_SUMMARY,
            )
        ],
    )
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
        later_applications=[
            LaterApplication(id=merge.id, at=merge_at, step_ids=[step.id for step in merge.steps]),
            LaterApplication(id=rebase.id, at=rebase_at, step_ids=[step.id for step in rebase.steps]),
        ],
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

    async def test_applications_their_steps_and_their_migration_records_have_the_values_of_the_contract(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)
        later_1, later_2 = seeded_query_history.later_applications

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=APPLICATIONS_QUERY,
        )

        def timestamp(value: str | None) -> Timestamp | None:
            return Timestamp(value) if value is not None else None

        def describe_step(step: dict[str, Any]) -> dict[str, Any]:
            return {
                "position": step["position"],
                "direction": step["direction"],
                "status": step["status"],
                "at": timestamp(step["at"]),
                "summary": step["summary"],
                "schema_change": step["schema_change"],
                "migrations": {
                    "count": step["migrations"]["count"],
                    "edges": [
                        {key: value for key, value in edge["node"].items() if key not in {"id", "updated_at"}}
                        for edge in step["migrations"]["edges"]
                    ],
                },
            }

        def describe(application: dict[str, Any]) -> dict[str, Any]:
            return {
                "id": application["id"],
                "type": application["type"],
                "status": application["status"],
                "branch": application["branch"],
                "source_branch": application["source_branch"],
                "branched_from": timestamp(application["branched_from"]),
                "at": Timestamp(application["at"]),
                "error": application["error"],
                "steps": {
                    "count": application["steps"]["count"],
                    "edges": [describe_step(edge["node"]) for edge in application["steps"]["edges"]],
                },
            }

        def load_step(
            schema_change: dict[str, Any], status: str, at: Timestamp, migrations: list[str]
        ) -> dict[str, Any]:
            return {
                "position": 0,
                "direction": "DIRECT",
                "status": status,
                "at": at,
                "summary": MAIN_SUMMARY,
                "schema_change": schema_change,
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

        assert {
            edge["node"]["id"]: {
                "count": edge["node"]["applications"]["count"],
                "edges": [describe(application["node"]) for application in edge["node"]["applications"]["edges"]],
            }
            for edge in data["edges"]
        } == {
            applied_1.id: {
                "count": 3,
                "edges": [
                    {
                        "id": applied_1.application_id,
                        "type": "LOAD",
                        "status": "APPLIED",
                        "branch": "main",
                        "source_branch": None,
                        "branched_from": None,
                        "at": applied_1.at,
                        "error": None,
                        "steps": {
                            "count": 1,
                            "edges": [
                                load_step(
                                    schema_change=first_schema_change,
                                    status="APPLIED",
                                    at=applied_1.at,
                                    migrations=["APPLIED", "FAILED"],
                                )
                            ],
                        },
                    },
                    {
                        "id": later_1.id,
                        "type": "MERGE",
                        "status": "APPLIED",
                        "branch": "main",
                        "source_branch": BRANCH_WITH_CHANGES,
                        "branched_from": None,
                        "at": later_1.at,
                        "error": None,
                        "steps": {
                            "count": 2,
                            "edges": [
                                {
                                    "position": 0,
                                    "direction": "DEFAULT_ON_BRANCH",
                                    "status": "APPLIED",
                                    "at": later_1.at,
                                    "summary": MAIN_SUMMARY,
                                    "schema_change": first_schema_change,
                                    "migrations": {"count": 0, "edges": []},
                                },
                                {
                                    "position": 1,
                                    "direction": "BRANCH_ON_DEFAULT",
                                    "status": "SKIPPED",
                                    "at": None,
                                    "summary": BRANCH_SUMMARY,
                                    "schema_change": None,
                                    "migrations": {"count": 0, "edges": []},
                                },
                            ],
                        },
                    },
                    {
                        "id": later_2.id,
                        "type": "REBASE",
                        "status": "RUNNING",
                        "branch": BRANCH_WITHOUT_CHANGE,
                        "source_branch": None,
                        "branched_from": applied_1.at,
                        "at": later_2.at,
                        "error": None,
                        "steps": {
                            "count": 1,
                            "edges": [
                                {
                                    "position": 0,
                                    "direction": "DEFAULT_ON_BRANCH",
                                    "status": "WAITING",
                                    "at": None,
                                    "summary": MAIN_SUMMARY,
                                    "schema_change": first_schema_change,
                                    "migrations": {"count": 0, "edges": []},
                                }
                            ],
                        },
                    },
                ],
            },
            failed.id: {
                "count": 1,
                "edges": [
                    {
                        "id": failed.application_id,
                        "type": "LOAD",
                        "status": "FAILED",
                        "branch": "main",
                        "source_branch": None,
                        "branched_from": None,
                        "at": failed.at,
                        "error": SEEDED_FAILURE_ERROR,
                        "steps": {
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
                                    status="FAILED",
                                    at=failed.at,
                                    migrations=["ROLLED_BACK", "FAILED"],
                                )
                            ],
                        },
                    }
                ],
            },
            applied_2.id: {
                "count": 1,
                "edges": [
                    {
                        "id": applied_2.application_id,
                        "type": "LOAD",
                        "status": "APPLIED",
                        "branch": "main",
                        "source_branch": None,
                        "branched_from": None,
                        "at": applied_2.at,
                        "error": None,
                        "steps": {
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
                                    status="APPLIED",
                                    at=applied_2.at,
                                    migrations=["APPLIED", "FAILED"],
                                )
                            ],
                        },
                    }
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
        merge, rebase = seeded_query_history.later_applications

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=APPLICATIONS_QUERY,
            variables={"steps_limit": 1, "steps_offset": 1},
        )

        applications = {edge["node"]["id"]: edge["node"]["applications"]["edges"] for edge in data["edges"]}
        assert {
            application["node"]["id"]: (
                application["node"]["steps"]["count"],
                [(step["node"]["id"], step["node"]["position"]) for step in application["node"]["steps"]["edges"]],
            )
            for application in applications[applied_1.id]
        } == {
            applied_1.application_id: (1, []),
            merge.id: (2, [(merge.step_ids[1], 1)]),
            rebase.id: (1, []),
        }

    async def test_steps_return_the_schema_change_they_read_their_error_and_their_left_out_operations(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)
        merge, rebase = seeded_query_history.later_applications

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
            (application["node"]["id"], step["node"]["position"]): (
                step["node"]["source_schema_change_id"],
                step["node"]["error"],
                step["node"]["left_out_operations"],
            )
            for edge in data["edges"]
            for application in edge["node"]["applications"]["edges"]
            for step in application["node"]["steps"]["edges"]
        } == {
            (applied_1.application_id, 0): (applied_1.id, None, []),
            (merge.id, 0): (applied_1.id, None, []),
            (
                merge.id,
                1,
            ): (
                DELETED_SCHEMA_CHANGE_ID,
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
            (rebase.id, 0): (applied_1.id, None, []),
            (failed.application_id, 0): (failed.id, SEEDED_FAILURE_ERROR, []),
            (applied_2.application_id, 0): (applied_2.id, None, []),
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
    async def test_applications_and_migration_records_come_in_pages_with_their_count(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        session_admin_scope_class: AccountSession,
        seeded_query_history: SeededQueryHistory,
        test_case: NestedPageCase,
    ) -> None:
        applied_1, failed, applied_2 = seeded_query_history.history.on_branch(default_branch_scope_class.name)
        later_1, later_2 = seeded_query_history.later_applications
        application_ids = {
            "applied_1": applied_1.application_id,
            "later_1": later_1.id,
            "later_2": later_2.id,
            "failed": failed.application_id,
            "applied_2": applied_2.application_id,
        }
        names = {application_id: name for name, application_id in application_ids.items()}

        data = await self._query_data(
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            query=APPLICATIONS_QUERY,
            variables=test_case.variables,
        )

        assert {
            edge["node"]["id"]: (
                edge["node"]["applications"]["count"],
                [
                    (
                        names[application["node"]["id"]],
                        sum(step["node"]["migrations"]["count"] for step in application["node"]["steps"]["edges"]),
                        [
                            migration["node"]["position"]
                            for step in application["node"]["steps"]["edges"]
                            for migration in step["node"]["migrations"]["edges"]
                        ],
                    )
                    for application in edge["node"]["applications"]["edges"]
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

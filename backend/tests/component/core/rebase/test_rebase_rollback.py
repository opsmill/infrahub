"""The rollback of a rebase that fails in a step or in its final check, and the rebases that follow it."""

from __future__ import annotations

import re
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

import pytest
from graphql import graphql

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import (
    GLOBAL_BRANCH_NAME,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD,
    SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE,
)
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.initialization import create_branch
from infrahub.core.rebase.errors import RebaseRolledBackError
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.enums import SchemaChangeApplicationStatus, SchemaChangeStepStatus
from infrahub.core.schema_change.factory import build_rebase_application_repository
from infrahub.core.timestamp import Timestamp
from infrahub.database.validation import verify_graph
from infrahub.graphql.initialization import prepare_graphql_params
from tests.component.core.rebase.changes_on_both_sides import (
    CREATED_ON_THE_BRANCH,
    OWNERS_AFTER_A_REBASE,
    WIDGET_KIND,
    assert_widgets_hold_the_values_of_both_sides,
    change_both_sides,
)
from tests.component.core.rebase.helpers import (
    USER_ID,
    FailingFinalCheck,
    build_context,
    build_orchestrator,
    read_hash_of_schema_in_database,
    read_statuses_of_rebase_applications,
    replace_collaborators,
    replace_in_step_applier,
    set_value_on_branch,
)
from tests.helpers.branch_edges import has_end_time, holds_previous_start_time, read_edges
from tests.helpers.branch_state import read_branch_state
from tests.helpers.failing_migration import MigrationFailure, failing_migration
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file

if TYPE_CHECKING:
    from collections.abc import Callable, Generator
    from contextlib import AbstractContextManager

    from infrahub.auth.session import AccountSession
    from infrahub.core.rebase.orchestrator import RebaseOrchestrator
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder
    from tests.component.core.rebase.changes_on_both_sides import ChangesOnBothSides

BRANCH_NAME = "changes-on-both-sides"
BRANCH_WITHOUT_SCHEMA_CHANGE = "no-schema-change"
HEIGHT = {"name": "height", "kind": "Number", "optional": True}
FIRST_OWNER_ON_THE_BRANCH = "second"
"""The first of the two values that the branch gave the `owner` of a widget."""

APPLIED = SchemaChangeApplicationStatus.APPLIED.value
ROLLED_BACK = SchemaChangeApplicationStatus.ROLLED_BACK.value


REBASE_APPLICATION_QUERY = """
query($branch: String!) {
  InfrahubSchemaChangeRebaseApplication(branch: $branch) {
    type
    status
    target_branch
    source_branch
    branched_from
    at
    error
    steps {
      edges {
        node {
          position
          direction
          status
          schema_change { branch }
          migrations { edges { node { migration_name path status errors } } }
        }
      }
    }
  }
}
"""


@contextmanager
def fail_in_migration(
    orchestrator: RebaseOrchestrator, *, migration_name: str, field_name: str
) -> Generator[RebaseOrchestrator]:
    """Give the orchestrator of a rebase whose migration of one attribute of the widget writes the nodes, then fails."""
    failure = MigrationFailure(
        kind=WIDGET_KIND,
        error="The migration failed on purpose",
        after_writes=True,
        migration_name=migration_name,
        field_name=field_name,
    )
    with failing_migration(failure=failure):
        yield orchestrator


@contextmanager
def fail_in_final_check(orchestrator: RebaseOrchestrator) -> Generator[RebaseOrchestrator]:
    """Give the orchestrator of a rebase whose steps are applied and whose final check fails."""
    yield replace_collaborators(
        orchestrator,
        build_step_applier=replace_in_step_applier(
            orchestrator.build_step_applier, final_check=FailingFinalCheck(kind=WIDGET_KIND)
        ),
    )


@dataclass(frozen=True)
class FailedRebaseCase:
    name: str
    fail: Callable[[RebaseOrchestrator], AbstractContextManager[RebaseOrchestrator]]
    reason: str
    """What failed, as the error of the rebase names it, without the version of the schema change."""

    nbr_applied_steps: int
    """The number of steps that were applied when the rebase failed."""


NBR_STEPS = 4
FAILED_REBASE_CASES = [
    FailedRebaseCase(
        name="first-step-of-the-default-branch",
        fail=partial(fail_in_migration, migration_name=SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD, field_name="size"),
        reason=(
            "the schema change 'testingwidget_size_add' failed in the migration node.attribute.add on "
            "schema/TestingWidget/size."
        ),
        nbr_applied_steps=0,
    ),
    FailedRebaseCase(
        name="last-step-of-the-default-branch",
        fail=partial(fail_in_migration, migration_name="attribute.name.update", field_name="paint"),
        reason=(
            "the schema change 'testingwidget_color_update' failed in the migration attribute.name.update on "
            "schema/TestingWidget/paint/name."
        ),
        nbr_applied_steps=1,
    ),
    FailedRebaseCase(
        name="first-step-of-the-branch",
        fail=partial(fail_in_migration, migration_name=SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD, field_name="weight"),
        reason=(
            "the schema change 'testingwidget_weight_add' failed in the migration node.attribute.add on "
            "schema/TestingWidget/weight."
        ),
        nbr_applied_steps=2,
    ),
    FailedRebaseCase(
        name="last-step-of-the-branch",
        fail=partial(fail_in_migration, migration_name=SCHEMA_UPDATE_NODE_ATTRIBUTE_REMOVE, field_name="note"),
        reason=(
            "the schema change 'testingwidget_note_remove' failed in the migration node.attribute.remove on "
            "schema/TestingWidget/note."
        ),
        nbr_applied_steps=3,
    ),
    FailedRebaseCase(
        name="final-check",
        fail=fail_in_final_check,
        reason="the final check failed. The stored schema differs from the planned schema for: 'TestingWidget'.",
        nbr_applied_steps=NBR_STEPS,
    ),
]


def _statuses_after_a_rollback(nbr_applied_steps: int) -> list[SchemaChangeStepStatus]:
    """Return the status of each step of a rolled-back rebase that failed once this number of steps was applied."""
    statuses = [SchemaChangeStepStatus.ROLLED_BACK] * nbr_applied_steps
    if nbr_applied_steps < NBR_STEPS:
        statuses.append(SchemaChangeStepStatus.FAILED)
    return statuses + [SchemaChangeStepStatus.NOT_REACHED] * (NBR_STEPS - len(statuses))


class TestRollbackOfARebase:
    """The tests share one database and run in order: each failed rebase leaves the branch as the next test finds it.

    The last two tests rebase the branches after another schema change of the default branch.
    """

    @pytest.fixture(scope="class")
    async def changes(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> ChangesOnBothSides:
        changes = await change_both_sides(db=db, default_branch=default_branch_scope_class, branch_name=BRANCH_NAME)
        await create_branch(db=db, branch_name=BRANCH_WITHOUT_SCHEMA_CHANGE)
        return changes

    @pytest.fixture(scope="class")
    async def next_schema_change_of_the_default_branch(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, changes: ChangesOnBothSides
    ) -> None:
        await load_schema_on_branch(
            db=db,
            branch=default_branch_scope_class,
            schema=SchemaRoot(**schema_file(kind_definition("Widget", attributes=[HEIGHT]))),
        )

    async def _build_orchestrator(
        self, db: InfrahubDatabase, default_branch: Branch, branch_name: str, cache: MemoryCache
    ) -> RebaseOrchestrator:
        return await build_orchestrator(
            db=db,
            default_branch=default_branch,
            branch=await Branch.get_by_name(db=db, name=branch_name),
            cache=cache,
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in FAILED_REBASE_CASES])
    async def test_rebase_that_fails_is_rolled_back_and_leaves_a_branch_that_accepts_a_write(
        self,
        case: FailedRebaseCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changes: ChangesOnBothSides,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        before = await read_branch_state(db=db, branch_name=BRANCH_NAME)
        global_edges_before = await read_edges(db=db, branch_name=GLOBAL_BRANCH_NAME)
        assert before.schema_hash is not None
        [edge_of_the_first_value] = [
            edge
            for edge in before.edges.values()
            if edge.edge_type == DatabaseEdgeType.HAS_VALUE.value
            and edge.end.properties.get("value") == FIRST_OWNER_ON_THE_BRANCH
        ]
        assert has_end_time(edge_of_the_first_value)
        orchestrator = await self._build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch_name=BRANCH_NAME, cache=memory_cache
        )

        with pytest.raises(RebaseRolledBackError) as exc_info, case.fail(orchestrator) as failing_orchestrator:
            await failing_orchestrator.rebase(
                context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
            )

        assert re.sub(r" \(version \d+\)", "", exc_info.value.message) == (
            f"Failed to rebase branch '{BRANCH_NAME}': {case.reason} The rebase was rolled back and the branch is "
            "unchanged. Rebase the branch again."
        )
        assert await read_branch_state(db=db, branch_name=BRANCH_NAME) == before
        assert await read_edges(db=db, branch_name=GLOBAL_BRANCH_NAME) == global_edges_before
        assert await read_hash_of_schema_in_database(db=db, branch_name=BRANCH_NAME) == before.schema_hash.main
        assert registry.schema.get_schema_branch(name=BRANCH_NAME).get_hash() == before.schema_hash.main
        assert (
            orchestrator.branch.active_schema_hash,
            orchestrator.branch.schema_changed_at,
            orchestrator.branch.branched_from,
        ) == (before.schema_hash, before.schema_changed_at, before.branched_from)
        application = await build_rebase_application_repository(db=db).get_latest_merge_application(branch=BRANCH_NAME)
        assert application is not None
        assert (application.application.status, application.application.error) == (
            SchemaChangeApplicationStatus.ROLLED_BACK,
            exc_info.value.message,
        )
        assert [step.status for step in application.steps] == _statuses_after_a_rollback(case.nbr_applied_steps)
        await verify_graph(db=db)

        await set_value_on_branch(
            db=db,
            cache=memory_cache,
            branch_name=BRANCH_NAME,
            node_id=changes.widget_ids[CREATED_ON_THE_BRANCH],
            attribute_name="owner",
            value=case.name,
        )

    async def test_next_rebase_applies_every_step_and_replaces_the_applications_of_the_failed_rebases(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changes: ChangesOnBothSides,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        orchestrator = await self._build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch_name=BRANCH_NAME, cache=memory_cache
        )
        started_after = Timestamp()

        result = await orchestrator.rebase(
            context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
        )

        assert await read_statuses_of_rebase_applications(db=db, branch_name=BRANCH_NAME) == {
            result.application_id: APPLIED
        }
        branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        assert (branch.status, branch.branched_from) == (BranchStatus.OPEN, result.rebase_at.to_string())
        assert result.rebase_at > started_after
        assert (branch.rebase_started_at, branch.status_before_rebase) == (None, None)
        edges = (await read_edges(db=db, branch_name=BRANCH_NAME)).values()
        assert min(edge.properties["from"] for edge in edges) == branch.branched_from
        assert [edge for edge in edges if holds_previous_start_time(edge)] == []
        assert [edge for edge in edges if has_end_time(edge) and edge.properties["to"] <= branch.branched_from] == []
        await assert_widgets_hold_the_values_of_both_sides(
            db=db,
            branch=branch,
            widget_ids=changes.widget_ids,
            owners={**OWNERS_AFTER_A_REBASE, CREATED_ON_THE_BRANCH: FAILED_REBASE_CASES[-1].name},
        )
        await verify_graph(db=db)

    async def test_query_returns_one_applied_application_with_the_steps_of_the_default_branch_first(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        changes: ChangesOnBothSides,
        session_admin_scope_class: AccountSession,
    ) -> None:
        """The branch that both sides changed is rebased, and `changes` holds it as it was before."""
        branch = await Branch.get_by_name(db=db, name=BRANCH_NAME)
        gql_params = await prepare_graphql_params(
            db=db, branch=default_branch_scope_class, account_session=session_admin_scope_class
        )
        result = await graphql(
            schema=gql_params.schema,
            source=REBASE_APPLICATION_QUERY,
            context_value=gql_params.context,
            root_value=None,
            variable_values={"branch": branch.name},
        )

        assert result.errors is None
        assert result.data is not None
        application = result.data["InfrahubSchemaChangeRebaseApplication"]
        steps = [edge["node"] for edge in application.pop("steps")["edges"]]
        times = (Timestamp(application.pop("branched_from")), Timestamp(application.pop("at")))
        assert times == (Timestamp(changes.branch.get_branched_from()), Timestamp(branch.get_branched_from()))
        assert application == {
            "type": "REBASE",
            "status": "APPLIED",
            "target_branch": branch.name,
            "source_branch": default_branch_scope_class.name,
            "error": None,
        }
        assert [
            (
                step["position"],
                step["direction"],
                step["status"],
                step["schema_change"]["branch"],
                [edge["node"] for edge in step["migrations"]["edges"]],
            )
            for step in steps
        ] == [
            (
                position,
                direction,
                "APPLIED",
                source_branch,
                [{"migration_name": migration_name, "path": path, "status": "APPLIED", "errors": []}],
            )
            for position, direction, source_branch, migration_name, path in (
                (0, "DEFAULT_ON_BRANCH", "main", "node.attribute.add", "schema/TestingWidget/size"),
                (1, "DEFAULT_ON_BRANCH", "main", "attribute.name.update", "schema/TestingWidget/paint/name"),
                (2, "BRANCH_ON_DEFAULT", branch.name, "node.attribute.add", "schema/TestingWidget/weight"),
                (3, "BRANCH_ON_DEFAULT", branch.name, "node.attribute.remove", "schema/TestingWidget/note"),
            )
        ]

    async def test_rebase_that_is_rolled_back_replaces_the_application_of_the_applied_rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        next_schema_change_of_the_default_branch: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        [applied_id] = await read_statuses_of_rebase_applications(db=db, branch_name=BRANCH_NAME)
        orchestrator = await self._build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch_name=BRANCH_NAME, cache=memory_cache
        )

        with (
            pytest.raises(
                RebaseRolledBackError,
                match=(
                    rf"^Failed to rebase branch '{BRANCH_NAME}': the schema change 'testingwidget_height_add' "
                    r"\(version \d+\) failed in the migration node\.attribute\.add on schema/TestingWidget/height\. "
                    r"The rebase was rolled back and the branch is unchanged\. Rebase the branch again\.$"
                ),
            ),
            fail_in_migration(
                orchestrator, migration_name=SCHEMA_UPDATE_NODE_ATTRIBUTE_ADD, field_name=HEIGHT["name"]
            ) as failing_orchestrator,
        ):
            await failing_orchestrator.rebase(
                context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
            )

        [(application_id, status)] = (
            await read_statuses_of_rebase_applications(db=db, branch_name=BRANCH_NAME)
        ).items()
        assert application_id != applied_id
        assert status == ROLLED_BACK
        await verify_graph(db=db)

    async def test_rebase_with_no_step_deletes_the_application_of_the_earlier_rebase(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        next_schema_change_of_the_default_branch: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        context = build_context(default_branch=default_branch_scope_class)
        orchestrator = await self._build_orchestrator(
            db=db,
            default_branch=default_branch_scope_class,
            branch_name=BRANCH_WITHOUT_SCHEMA_CHANGE,
            cache=memory_cache,
        )
        result = await orchestrator.rebase(context=context, user_id=USER_ID)
        assert await read_statuses_of_rebase_applications(db=db, branch_name=BRANCH_WITHOUT_SCHEMA_CHANGE) == {
            result.application_id: APPLIED
        }

        result = await orchestrator.rebase(context=context, user_id=USER_ID)

        assert result.application_id is None
        assert await read_statuses_of_rebase_applications(db=db, branch_name=BRANCH_WITHOUT_SCHEMA_CHANGE) == {}
        await verify_graph(db=db)

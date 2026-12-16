"""The mutations that recalculate the impact of a staged schema change and that discard the staged schema change."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

import pytest
from graphql import parse

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.account import GlobalPermission
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.factory import build_schema_change_impact_repository, build_schema_change_repository
from infrahub.core.timestamp import Timestamp
from infrahub.events.schema_change_action import SchemaChangeDiscardedEvent
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.api.dependencies import build_graphql_query_permission_checker
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.middleware import branch_status_middleware
from infrahub.services import InfrahubServices
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE
from tests.adapters.cache import MemoryCache
from tests.adapters.event import FailingInfrahubEvent, MemoryInfrahubEvent
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import ContextRecordingWorkflow
from tests.component.core.schema_change.helpers import complete_staged_impact
from tests.helpers.db_validation import count_branch_edges_since
from tests.helpers.graphql import graphql
from tests.helpers.permissions import define_permissions
from tests.helpers.schema_change import build_seeded_operations, read_schema_change_records

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.models import SchemaChangeImpact
    from infrahub.core.schema_change.repository import StagedSchemaChange
    from infrahub.database import InfrahubDatabase

CALCULATE = """
mutation {
    SchemaChangeStagedImpactCalculate {
        ok
        task {
            id
        }
    }
}
"""
DISCARD = """
mutation {
    SchemaChangeStagedDiscard {
        ok
    }
}
"""

MANAGE_SCHEMA = GlobalPermission(
    action=GlobalPermissions.MANAGE_SCHEMA.value, decision=PermissionDecision.ALLOW_ALL.value
)
EDIT_DEFAULT_BRANCH = GlobalPermission(
    action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_ALL.value
)
NOT_STARTED_ERROR = "The calculation could not be started."
STAGING_ACCOUNT_ID = "9d1f4f0e-0f8c-4a0f-8a3c-2b1f6f0e7d55"


class Requester(StrEnum):
    SCHEMA_OWNER = "schema-owner"
    """Holds `manage_schema` and `edit_default_branch`."""

    BRANCH_SCHEMA_OWNER = "branch-schema-owner"
    """Holds `manage_schema` only."""

    EDITOR = "editor"
    """Holds `edit_default_branch` only."""


class BranchState(StrEnum):
    OPEN = "open"
    MERGED = "merged"
    NEED_REBASE = "need-rebase"
    MERGING = "merging"


@dataclass(frozen=True)
class MutationOutcome:
    data: dict[str, JsonValue] | None
    errors: list[str]


@dataclass
class StagingEnvironment:
    db: InfrahubDatabase
    default_branch: Branch
    sessions: dict[Requester, AccountSession]
    workflow: ContextRecordingWorkflow = field(default_factory=ContextRecordingWorkflow)
    events: MemoryInfrahubEvent = field(default_factory=MemoryInfrahubEvent)
    cache: MemoryCache = field(default_factory=MemoryCache)

    async def create_branch(self, name: str, *, staged: bool = True) -> StagedSchemaChange | None:
        """Create a branch, and stage a schema change on it with a running impact unless `staged` is false."""
        await create_branch(db=self.db, branch_name=name)
        if not staged:
            return None
        return await self.stage(branch_name=name)

    async def stage(self, branch_name: str) -> StagedSchemaChange:
        return await build_schema_change_repository(db=self.db).stage_schema_change(
            branch=branch_name,
            operations=build_seeded_operations(nbr_operations=2),
            at=Timestamp(),
            user_id=STAGING_ACCOUNT_ID,
        )

    async def set_branch_state(self, branch_name: str, state: BranchState) -> None:
        match state:
            case BranchState.OPEN:
                return
            case BranchState.MERGING:
                await MergeWriteBlocker(cache=self.cache).set(branch=branch_name, state=MergeProtectionState.MERGING)
            case BranchState.MERGED | BranchState.NEED_REBASE:
                branch = await Branch.get_by_name(db=self.db, name=branch_name)
                branch.status = BranchStatus.MERGED if state == BranchState.MERGED else BranchStatus.NEED_REBASE
                await branch.save(db=self.db)

    async def end_merge(self) -> None:
        await MergeWriteBlocker(cache=self.cache).delete()

    async def read_impact(self, schema_change_id: str) -> SchemaChangeImpact:
        impacts = await build_schema_change_impact_repository(db=self.db).get_schema_change_impacts(
            schema_change_ids=[schema_change_id]
        )
        return impacts[schema_change_id]

    async def run(
        self, query: str, *, branch_name: str, requester: Requester, events: MemoryInfrahubEvent | None = None
    ) -> MutationOutcome:
        """Run a mutation as the GraphQL endpoint does: the permission checkers, then the branch status middleware.

        The events go to `events` when given, otherwise to the events of the environment.
        """
        self.workflow.reset()
        self.workflow.task_ids.clear()
        self.events.events.clear()
        branch = await Branch.get_by_name(db=self.db, name=branch_name)
        branch.update_schema_hash()
        account_session = self.sessions[requester]
        service = await InfrahubServices.new(
            database=self.db,
            message_bus=BusRecorder(),
            cache=self.cache,
            event=self.events if events is None else events,
            workflow=self.workflow,
        )
        gql_params = await prepare_graphql_params(
            db=self.db, branch=branch, service=service, account_session=account_session
        )
        document = parse(query)
        analyzed_query = InfrahubGraphQLQueryAnalyzer(
            query=query,
            schema=gql_params.schema,
            schema_branch=registry.schema.get_schema_branch(name=branch.name),
            branch=branch,
            document=document,
        )
        try:
            await build_graphql_query_permission_checker().check(
                db=self.db,
                account_session=account_session,
                analyzed_query=analyzed_query,
                query_parameters=gql_params,
                branch=branch,
            )
        except PermissionDeniedError as exc:
            return MutationOutcome(data=None, errors=[exc.message])
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
            middleware=branch_status_middleware(document),
        )
        return MutationOutcome(data=result.data, errors=[error.message for error in result.errors or []])


async def create_session(
    db: InfrahubDatabase, requester: Requester, permissions: list[GlobalPermission]
) -> AccountSession:
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name=requester.value, account_type="User", password="Staging-Password-123")
    await account.save(db=db)
    await define_permissions(
        account=account,
        db=db,
        global_permissions=permissions,
        role_name=f"{requester.value}-role",
        group_name=f"{requester.value}-group",
    )
    return AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id)


@pytest.fixture(scope="class")
async def environment(
    db: InfrahubDatabase,
    default_permission_backend_scope_class: None,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: SchemaBranch,
) -> StagingEnvironment:
    """Create one account for each requester; each test adds the branches it needs."""
    sessions = {
        Requester.SCHEMA_OWNER: await create_session(
            db=db, requester=Requester.SCHEMA_OWNER, permissions=[MANAGE_SCHEMA, EDIT_DEFAULT_BRANCH]
        ),
        Requester.BRANCH_SCHEMA_OWNER: await create_session(
            db=db, requester=Requester.BRANCH_SCHEMA_OWNER, permissions=[MANAGE_SCHEMA]
        ),
        Requester.EDITOR: await create_session(db=db, requester=Requester.EDITOR, permissions=[EDIT_DEFAULT_BRANCH]),
    }
    return StagingEnvironment(db=db, default_branch=default_branch_scope_class, sessions=sessions)


@dataclass(frozen=True)
class RefusalCase:
    name: str
    expected_error: str
    requester: Requester = Requester.SCHEMA_OWNER
    on_default_branch: bool = False
    staged: bool = True
    branch_state: BranchState = BranchState.OPEN

    @property
    def branch_name(self) -> str:
        return f"refused-{self.name}"

    def expected_message(self, branch_name: str) -> str:
        return self.expected_error.format(branch=branch_name)


WITHOUT_MANAGE_SCHEMA = RefusalCase(
    name="without-manage-schema", requester=Requester.EDITOR, expected_error="You are not allowed to manage the schema"
)
NO_STAGED_CHANGE = RefusalCase(
    name="no-staged-change", staged=False, expected_error="No schema change is staged on branch '{branch}'."
)
MERGED_BRANCH = RefusalCase(
    name="merged-branch",
    branch_state=BranchState.MERGED,
    expected_error="Branch '{branch}' has been merged and is read-only. No modifications are allowed.",
)

DEFAULT_BRANCH_WITHOUT_EDIT_DEFAULT_BRANCH = RefusalCase(
    name="default-branch-without-edit-default-branch",
    requester=Requester.BRANCH_SCHEMA_OWNER,
    on_default_branch=True,
    expected_error="You are not allowed to change data in the default branch",
)

CALCULATE_REFUSALS: list[RefusalCase] = [
    WITHOUT_MANAGE_SCHEMA,
    DEFAULT_BRANCH_WITHOUT_EDIT_DEFAULT_BRANCH,
    NO_STAGED_CHANGE,
    MERGED_BRANCH,
    RefusalCase(
        name="branch-that-needs-a-rebase",
        branch_state=BranchState.NEED_REBASE,
        expected_error="Branch {branch} must be rebased before any updates can be made",
    ),
    RefusalCase(
        name="while-a-merge-runs",
        branch_state=BranchState.MERGING,
        expected_error="Branch '{branch}' is being merged and is read-only. No modifications are allowed.",
    ),
]

DISCARD_REFUSALS: list[RefusalCase] = [
    WITHOUT_MANAGE_SCHEMA,
    DEFAULT_BRANCH_WITHOUT_EDIT_DEFAULT_BRANCH,
    NO_STAGED_CHANGE,
    MERGED_BRANCH,
]


async def prepare_refusal(environment: StagingEnvironment, case: RefusalCase, prefix: str) -> str:
    """Create the branch of a refusal case in its state, and return its name."""
    if case.on_default_branch:
        await environment.stage(branch_name=environment.default_branch.name)
        return environment.default_branch.name
    branch_name = f"{prefix}-{case.branch_name}"
    await environment.create_branch(name=branch_name, staged=case.staged)
    await environment.set_branch_state(branch_name=branch_name, state=case.branch_state)
    return branch_name


class TestSchemaChangeStagedImpactCalculate:
    async def test_calculation_replaces_a_done_impact_with_a_running_one_and_returns_its_task(
        self, environment: StagingEnvironment
    ) -> None:
        branch_name = "recalculate-done"
        staged = await environment.create_branch(name=branch_name)
        assert staged is not None
        assert await complete_staged_impact(
            db=environment.db, staged=staged, operations=build_seeded_operations(nbr_operations=2)
        )

        outcome = await environment.run(CALCULATE, branch_name=branch_name, requester=Requester.SCHEMA_OWNER)

        assert outcome.errors == []
        impact = await environment.read_impact(schema_change_id=staged.schema_change_id)
        assert impact.uuid != staged.impact_id
        assert impact.status == SchemaChangeImpactStatus.RUNNING
        assert impact.calculated_by == environment.sessions[Requester.SCHEMA_OWNER].account_id
        assert (
            await build_schema_change_impact_repository(db=environment.db).get_impact(impact_id=staged.impact_id)
            is None
        )
        assert [(call["workflow"], call["parameters"]) for call in environment.workflow.submit_calls] == [
            (SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE, {"branch_name": branch_name, "impact_id": impact.uuid})
        ]
        [task_id] = environment.workflow.task_ids
        assert outcome.data == {"SchemaChangeStagedImpactCalculate": {"ok": True, "task": {"id": task_id}}}
        assert environment.events.events == []

    async def test_calculation_replaces_an_impact_left_running(self, environment: StagingEnvironment) -> None:
        branch_name = "recalculate-running"
        staged = await environment.create_branch(name=branch_name)
        assert staged is not None

        outcome = await environment.run(CALCULATE, branch_name=branch_name, requester=Requester.BRANCH_SCHEMA_OWNER)

        assert outcome.errors == []
        impact = await environment.read_impact(schema_change_id=staged.schema_change_id)
        assert impact.uuid != staged.impact_id
        assert impact.status == SchemaChangeImpactStatus.RUNNING
        assert impact.error is None
        assert [call["parameters"] for call in environment.workflow.submit_calls] == [
            {"branch_name": branch_name, "impact_id": impact.uuid}
        ]

    async def test_submission_that_raises_leaves_the_impact_failed_and_returns_the_error(
        self, environment: StagingEnvironment
    ) -> None:
        branch_name = "recalculate-not-started"
        staged = await environment.create_branch(name=branch_name)
        assert staged is not None
        environment.workflow.failures.append(RuntimeError("The task server did not answer"))

        outcome = await environment.run(CALCULATE, branch_name=branch_name, requester=Requester.SCHEMA_OWNER)

        impact = await environment.read_impact(schema_change_id=staged.schema_change_id)
        assert outcome.errors == [
            f"The calculation of the impact of the schema change staged on the branch '{branch_name}' did not start, "
            "because the request to the task manager failed. The impact is marked as failed. Recalculate the impact "
            "once the task manager is available again."
        ]
        assert outcome.data == {"SchemaChangeStagedImpactCalculate": None}
        assert impact.uuid != staged.impact_id
        assert impact.status == SchemaChangeImpactStatus.FAILED
        assert impact.error == NOT_STARTED_ERROR
        assert environment.workflow.submit_calls == []

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CALCULATE_REFUSALS])
    async def test_calculation_is_refused(self, environment: StagingEnvironment, case: RefusalCase) -> None:
        branch_name = await prepare_refusal(environment=environment, case=case, prefix="calculate")
        before = await read_schema_change_records(db=environment.db)

        try:
            outcome = await environment.run(CALCULATE, branch_name=branch_name, requester=case.requester)
        finally:
            await environment.end_merge()

        assert outcome.errors == [case.expected_message(branch_name=branch_name)]
        assert environment.workflow.submit_calls == []
        assert await read_schema_change_records(db=environment.db) == before


@dataclass(frozen=True)
class DiscardCase:
    name: str
    branch_state: BranchState
    requester: Requester = Requester.BRANCH_SCHEMA_OWNER


DISCARD_CASES: list[DiscardCase] = [
    DiscardCase(name="open-branch", branch_state=BranchState.OPEN),
    DiscardCase(name="branch-that-needs-a-rebase", branch_state=BranchState.NEED_REBASE),
    DiscardCase(name="while-a-merge-runs", branch_state=BranchState.MERGING),
]


class TestSchemaChangeStagedDiscard:
    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DISCARD_CASES])
    async def test_discard_deletes_the_staged_change_and_its_impact_and_sends_an_event(
        self, environment: StagingEnvironment, case: DiscardCase
    ) -> None:
        branch_name = f"discard-{case.name}"
        before = await read_schema_change_records(db=environment.db)
        staged = await environment.create_branch(name=branch_name)
        assert staged is not None
        assert await complete_staged_impact(
            db=environment.db, staged=staged, operations=build_seeded_operations(nbr_operations=2)
        )
        with_staged = await read_schema_change_records(db=environment.db)
        await environment.create_branch(name=f"kept-{case.name}")
        with_both = await read_schema_change_records(db=environment.db)
        await environment.set_branch_state(branch_name=branch_name, state=case.branch_state)
        schema_hash_before = (await Branch.get_by_name(db=environment.db, name=branch_name)).active_schema_hash.main
        discarded_at = Timestamp().to_string()

        try:
            outcome = await environment.run(DISCARD, branch_name=branch_name, requester=case.requester)
        finally:
            await environment.end_merge()

        assert outcome.errors == []
        assert outcome.data == {"SchemaChangeStagedDiscard": {"ok": True}}
        stored_branch = await Branch.get_by_name(db=environment.db, name=branch_name)
        assert stored_branch.active_schema_hash.main == schema_hash_before
        assert await count_branch_edges_since(db=environment.db, branch_name=branch_name, at=discarded_at) == 0
        discarded_ids = set(with_staged) - set(before)
        assert await read_schema_change_records(db=environment.db) == {
            uuid: record for uuid, record in with_both.items() if uuid not in discarded_ids
        }
        [event] = environment.events.events
        assert isinstance(event, SchemaChangeDiscardedEvent)
        assert event.get_payload() == {"branch_name": branch_name, "schema_change_id": staged.schema_change_id}
        assert event.meta.account_id == environment.sessions[case.requester].account_id
        assert event.meta.context.branch.name == branch_name

    async def test_discard_whose_event_cannot_be_sent_still_succeeds(self, environment: StagingEnvironment) -> None:
        branch_name = "discard-event-not-sent"
        before = await read_schema_change_records(db=environment.db)
        await environment.create_branch(name=branch_name)

        outcome = await environment.run(
            DISCARD,
            branch_name=branch_name,
            requester=Requester.BRANCH_SCHEMA_OWNER,
            events=FailingInfrahubEvent(failing_kind=SchemaChangeDiscardedEvent),
        )

        assert outcome.errors == []
        assert outcome.data == {"SchemaChangeStagedDiscard": {"ok": True}}
        assert await read_schema_change_records(db=environment.db) == before

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DISCARD_REFUSALS])
    async def test_discard_is_refused(self, environment: StagingEnvironment, case: RefusalCase) -> None:
        branch_name = await prepare_refusal(environment=environment, case=case, prefix="discard")
        before = await read_schema_change_records(db=environment.db)

        outcome = await environment.run(DISCARD, branch_name=branch_name, requester=case.requester)

        assert outcome.errors == [case.expected_message(branch_name=branch_name)]
        assert environment.events.events == []
        assert await read_schema_change_records(db=environment.db) == before

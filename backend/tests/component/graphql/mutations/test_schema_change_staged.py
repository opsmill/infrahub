"""The mutations that recalculate the impact of a staged schema change, that apply it and that discard it."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

import pytest
from graphql import parse

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.components import ComponentType
from infrahub.context import InfrahubContext
from infrahub.core.account import GlobalPermission
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.registry import registry
from infrahub.core.schema_change.constants import SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE
from infrahub.core.schema_change.enums import SchemaChangeImpactStatus
from infrahub.core.schema_change.factory import build_schema_change_impact_repository, build_schema_change_repository
from infrahub.core.timestamp import Timestamp
from infrahub.events.schema_change_action import SchemaChangeDiscardedEvent
from infrahub.exceptions import PermissionDeniedError
from infrahub.graphql.analyzer import InfrahubGraphQLQueryAnalyzer
from infrahub.graphql.api.dependencies import build_graphql_query_permission_checker
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.graphql.middleware import branch_status_middleware
from infrahub.lock import get_lock_cache_key
from infrahub.services import InfrahubServices
from infrahub.services.component import InfrahubComponent
from infrahub.workflows.catalogue import SCHEMA_CHANGE_STAGED_APPLY, SCHEMA_CHANGE_STAGED_IMPACT_CALCULATE
from tests.adapters.cache import MemoryCache
from tests.adapters.event import FailingInfrahubEvent, MemoryInfrahubEvent
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import ContextRecordingWorkflow
from tests.component.core.schema_change.helpers import complete_staged_impact, pinned_apply_grace_period
from tests.helpers.db_validation import count_branch_edges_since
from tests.helpers.graphql import graphql
from tests.helpers.permissions import define_permissions
from tests.helpers.schema_change import build_seeded_operations, read_schema_change_records

if TYPE_CHECKING:
    from collections.abc import Iterator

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
APPLY = """
mutation ($schema_change_id: String!) {
    SchemaChangeStagedApply(schema_change_id: $schema_change_id) {
        ok
        task {
            id
        }
    }
}
"""
DISCARD = """
mutation ($schema_change_id: String!) {
    SchemaChangeStagedDiscard(schema_change_id: $schema_change_id) {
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
STOPPED_WORKER_ID = "task-worker-stopped"
NOT_STAGED_SCHEMA_CHANGE_ID = "0b6f2c1e-4d3a-4e5f-9a8b-7c6d5e4f3a2b"
"""The schema change that a request names on a branch that stages none."""
APPLY_STOPPED_ERROR = (
    "An apply of the schema change staged on branch '{branch}' stopped before it ended. "
    "Run 'infrahub recover apply {branch}' to roll it back."
)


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


class ApplyProgress(StrEnum):
    NOT_STARTED = "not-started"
    STOPPED = "stopped"
    """An apply started an hour ago, and a worker that is not active holds its lock."""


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
        staged = await build_schema_change_repository(db=self.db).stage_schema_change(
            branch=branch_name,
            operations=build_seeded_operations(nbr_operations=2),
            at=Timestamp(),
            user_id=STAGING_ACCOUNT_ID,
        )
        assert staged is not None, f"The staging on the branch {branch_name} wrote nothing"
        return staged

    async def start_apply(self, staged: StagedSchemaChange, branch_name: str, progress: ApplyProgress) -> None:
        """Leave the running records of an apply of the staged schema change, and its lock, as the progress describes."""
        if progress == ApplyProgress.NOT_STARTED:
            return
        started_at = Timestamp().subtract(hours=1)
        started = await build_schema_change_repository(db=self.db).start_staged_apply(
            schema_change_id=staged.schema_change_id,
            branch=branch_name,
            at=started_at,
            branch_schema_changed_at=None,
            user_id=STAGING_ACCOUNT_ID,
        )
        assert started is not None
        await self.cache.set(
            key=get_lock_cache_key(name=branch_name, namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE),
            value=f"{started_at.to_string()}::{STOPPED_WORKER_ID}",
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
        self,
        query: str,
        *,
        branch_name: str,
        requester: Requester,
        variables: dict[str, str] | None = None,
        events: MemoryInfrahubEvent | None = None,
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
        message_bus = BusRecorder()
        service = await InfrahubServices.new(
            database=self.db,
            message_bus=message_bus,
            cache=self.cache,
            event=self.events if events is None else events,
            workflow=self.workflow,
            component=InfrahubComponent(
                cache=self.cache, db=self.db, message_bus=message_bus, component_type=ComponentType.API_SERVER
            ),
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
            variable_values=variables or {},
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


@pytest.fixture
def apply_grace_period() -> Iterator[None]:
    with pinned_apply_grace_period():
        yield


@dataclass(frozen=True)
class RefusalCase:
    name: str
    expected_error: str
    requester: Requester = Requester.SCHEMA_OWNER
    on_default_branch: bool = False
    staged: bool = True
    branch_state: BranchState = BranchState.OPEN
    apply_progress: ApplyProgress = ApplyProgress.NOT_STARTED
    replaced: bool = False
    """The request names the staged schema change that a new staging then replaced."""

    @property
    def branch_name(self) -> str:
        return f"refused-{self.name}"

    def expected_message(self, branch_name: str, schema_change_id: str) -> str:
        return self.expected_error.format(branch=branch_name, schema_change_id=schema_change_id)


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
AFTER_AN_APPLY_STOPPED = RefusalCase(
    name="after-an-apply-stopped", apply_progress=ApplyProgress.STOPPED, expected_error=APPLY_STOPPED_ERROR
)
"""The state of an apply that refuses a request; the unit tests of the gate cover every state."""
REPLACED = RefusalCase(
    name="replaced",
    replaced=True,
    expected_error=(
        "The schema change '{schema_change_id}' is not the one staged on branch '{branch}'. "
        "Read the staged schema change of the branch again, and review it before you apply or discard it."
    ),
)

DEFAULT_BRANCH_WITHOUT_EDIT_DEFAULT_BRANCH = RefusalCase(
    name="default-branch-without-edit-default-branch",
    requester=Requester.BRANCH_SCHEMA_OWNER,
    on_default_branch=True,
    expected_error="You are not allowed to change data in the default branch",
)

BLOCKED_BRANCHES: list[RefusalCase] = [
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

CALCULATE_REFUSALS: list[RefusalCase] = [*BLOCKED_BRANCHES, AFTER_AN_APPLY_STOPPED]
APPLY_REFUSALS: list[RefusalCase] = [*BLOCKED_BRANCHES, AFTER_AN_APPLY_STOPPED, REPLACED]
DISCARD_REFUSALS: list[RefusalCase] = [
    WITHOUT_MANAGE_SCHEMA,
    DEFAULT_BRANCH_WITHOUT_EDIT_DEFAULT_BRANCH,
    NO_STAGED_CHANGE,
    MERGED_BRANCH,
    AFTER_AN_APPLY_STOPPED,
    REPLACED,
]


@dataclass(frozen=True)
class PreparedRefusal:
    branch_name: str
    schema_change_id: str
    """The schema change that the request names."""

    @property
    def variables(self) -> dict[str, str]:
        return {"schema_change_id": self.schema_change_id}


async def prepare_refusal(environment: StagingEnvironment, case: RefusalCase, prefix: str) -> PreparedRefusal:
    """Create the branch of a refusal case in its state, and return its name with the schema change the request names.

    Raises:
        ValueError: When the case sets a state that its branch cannot take, which the case would then ignore.

    """
    if case.on_default_branch and (
        not case.staged
        or case.branch_state != BranchState.OPEN
        or case.apply_progress != ApplyProgress.NOT_STARTED
        or case.replaced
    ):
        raise ValueError(f"The case {case.name} on the default branch sets a state that only another branch takes")
    if not case.staged and (case.apply_progress != ApplyProgress.NOT_STARTED or case.replaced):
        raise ValueError(f"The case {case.name} sets an apply or a replacement of a schema change it does not stage")
    if case.on_default_branch:
        on_default_branch = await environment.stage(branch_name=environment.default_branch.name)
        return PreparedRefusal(
            branch_name=environment.default_branch.name, schema_change_id=on_default_branch.schema_change_id
        )
    branch_name = f"{prefix}-{case.branch_name}"
    staged = await environment.create_branch(name=branch_name, staged=case.staged)
    if staged is not None:
        if case.replaced:
            await environment.stage(branch_name=branch_name)
        await environment.start_apply(staged=staged, branch_name=branch_name, progress=case.apply_progress)
    await environment.set_branch_state(branch_name=branch_name, state=case.branch_state)
    return PreparedRefusal(
        branch_name=branch_name,
        schema_change_id=NOT_STAGED_SCHEMA_CHANGE_ID if staged is None else staged.schema_change_id,
    )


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
            f"The calculation of the impact {impact.uuid} of the schema change staged on the branch {branch_name} was "
            "not submitted, because its submission raised an error. The impact was set to failed."
        ]
        assert outcome.data == {"SchemaChangeStagedImpactCalculate": None}
        assert impact.uuid != staged.impact_id
        assert impact.status == SchemaChangeImpactStatus.FAILED
        assert impact.error == NOT_STARTED_ERROR
        assert environment.workflow.submit_calls == []

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in CALCULATE_REFUSALS])
    @pytest.mark.usefixtures("apply_grace_period")
    async def test_calculation_is_refused(self, environment: StagingEnvironment, case: RefusalCase) -> None:
        prepared = await prepare_refusal(environment=environment, case=case, prefix="calculate")
        before = await read_schema_change_records(db=environment.db)

        try:
            outcome = await environment.run(CALCULATE, branch_name=prepared.branch_name, requester=case.requester)
        finally:
            await environment.end_merge()

        assert outcome.errors == [
            case.expected_message(branch_name=prepared.branch_name, schema_change_id=prepared.schema_change_id)
        ]
        assert environment.workflow.submit_calls == []
        assert await read_schema_change_records(db=environment.db) == before


class TestSchemaChangeStagedApply:
    async def test_apply_submits_the_apply_of_the_branch_and_returns_its_task(
        self, environment: StagingEnvironment
    ) -> None:
        branch_name = "apply-staged"
        staged = await environment.create_branch(name=branch_name)
        assert staged is not None
        before = await read_schema_change_records(db=environment.db)

        outcome = await environment.run(
            APPLY,
            branch_name=branch_name,
            requester=Requester.BRANCH_SCHEMA_OWNER,
            variables={"schema_change_id": staged.schema_change_id},
        )

        assert outcome.errors == []
        assert [(call["workflow"], call["parameters"], call["tags"]) for call in environment.workflow.submit_calls] == [
            (
                SCHEMA_CHANGE_STAGED_APPLY,
                {"branch_name": branch_name, "schema_change_id": staged.schema_change_id},
                [f"infrahub.app/branch/{branch_name}"],
            )
        ]
        context = environment.workflow.contexts[-1]
        assert isinstance(context, InfrahubContext)
        assert context.account.account_id == environment.sessions[Requester.BRANCH_SCHEMA_OWNER].account_id
        [task_id] = environment.workflow.task_ids
        assert outcome.data == {"SchemaChangeStagedApply": {"ok": True, "task": {"id": task_id}}}
        assert await read_schema_change_records(db=environment.db) == before
        assert environment.events.events == []

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in APPLY_REFUSALS])
    @pytest.mark.usefixtures("apply_grace_period")
    async def test_apply_is_refused(self, environment: StagingEnvironment, case: RefusalCase) -> None:
        prepared = await prepare_refusal(environment=environment, case=case, prefix="apply")
        before = await read_schema_change_records(db=environment.db)

        try:
            outcome = await environment.run(
                APPLY, branch_name=prepared.branch_name, requester=case.requester, variables=prepared.variables
            )
        finally:
            await environment.end_merge()

        assert outcome.errors == [
            case.expected_message(branch_name=prepared.branch_name, schema_change_id=prepared.schema_change_id)
        ]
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
            outcome = await environment.run(
                DISCARD,
                branch_name=branch_name,
                requester=case.requester,
                variables={"schema_change_id": staged.schema_change_id},
            )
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
        staged = await environment.create_branch(name=branch_name)
        assert staged is not None

        outcome = await environment.run(
            DISCARD,
            branch_name=branch_name,
            requester=Requester.BRANCH_SCHEMA_OWNER,
            variables={"schema_change_id": staged.schema_change_id},
            events=FailingInfrahubEvent(failing_kind=SchemaChangeDiscardedEvent),
        )

        assert outcome.errors == []
        assert outcome.data == {"SchemaChangeStagedDiscard": {"ok": True}}
        assert await read_schema_change_records(db=environment.db) == before

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in DISCARD_REFUSALS])
    @pytest.mark.usefixtures("apply_grace_period")
    async def test_discard_is_refused(self, environment: StagingEnvironment, case: RefusalCase) -> None:
        prepared = await prepare_refusal(environment=environment, case=case, prefix="discard")
        before = await read_schema_change_records(db=environment.db)

        outcome = await environment.run(
            DISCARD, branch_name=prepared.branch_name, requester=case.requester, variables=prepared.variables
        )

        assert outcome.errors == [
            case.expected_message(branch_name=prepared.branch_name, schema_change_id=prepared.schema_change_id)
        ]
        assert environment.events.events == []
        assert await read_schema_change_records(db=environment.db) == before

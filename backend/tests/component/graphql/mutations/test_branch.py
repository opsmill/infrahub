from collections.abc import AsyncGenerator, Generator
from dataclasses import dataclass
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fast_depends import Provider
from infrahub_sdk.client import InfrahubClient

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.branch.status_checker import MERGE_RECOVERY_REQUIRED_MESSAGE
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import InfrahubKind, RepositoryInternalStatus, RepositorySyncStatus
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_blocker import MergeProtectionState, MergeWriteBlocker
from infrahub.core.node import Node
from infrahub.core.rebase.constants import BRANCH_REBASE_LOCK_NAMESPACE
from infrahub.core.rebase.factory import build_stopped_rebase_ender
from infrahub.core.rebase.refresh_announcer import SilentBranchRefreshAnnouncer
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.rebase.stopped_rebase_ender import StoppedRebaseOutcome
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from infrahub.exceptions import BranchNotFoundError, MergeRefusedError
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.lock import get_lock_cache_key
from infrahub.services import InfrahubServices
from infrahub.services.adapters.workflow.local import WorkflowLocalExecution
from infrahub.worker import WORKER_IDENTITY
from infrahub.workers.dependencies import build_cache, build_component, build_database, build_message_bus
from infrahub.workflows.catalogue import BRANCH_DELETE, BRANCH_REBASE
from tests.adapters.cache import MemoryCache
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import WorkflowRecorder
from tests.component.core.schema_change.staging.helpers import seed_stopped_apply
from tests.helpers.component import build_worker_component
from tests.helpers.dependency_override import override_dependency
from tests.helpers.grace_period import pinned_grace_period
from tests.helpers.graphql import graphql, graphql_mutation
from tests.helpers.test_app import TestInfrahubApp
from tests.helpers.workflow_override import override_workflow

BRANCH_CREATE = """
mutation(
    $name: String!
    $description: String
    $originBranch: String
    $branchedFrom: String
    $syncWithGit: Boolean
) {
    BranchCreate(
        data: {
            name: $name
            description: $description
            origin_branch: $originBranch
            branched_from: $branchedFrom
            sync_with_git: $syncWithGit
        }
    ) {
        ok
        object {
            id
            name
            description
            origin_branch
            branched_from
            sync_with_git
        }
    }
}
"""

BRANCHED_FROM_ERROR = "branched_from input is deprecated and cannot be set, it will be the create time of the branch."


@dataclass
class RejectedInputTestCase:
    name: str
    """Descriptive name for the test scenario."""

    branch_name: str
    """Name of the branch the mutation attempts to create."""

    variables: dict[str, Any]
    """Optional BranchCreate input variables sent alongside the branch name."""

    expected_message: str
    """The exact GraphQL error message the mutation must return."""


REJECTED_INPUT_TEST_CASES: list[RejectedInputTestCase] = [
    RejectedInputTestCase(
        name="branched_from_timestamp_rejected",
        branch_name="own-branched-from",
        variables={"branchedFrom": "2020-01-01T00:00:00.000Z"},
        expected_message=BRANCHED_FROM_ERROR,
    ),
    RejectedInputTestCase(
        name="branched_from_empty_string_rejected",
        branch_name="empty-branched-from",
        variables={"branchedFrom": ""},
        expected_message=BRANCHED_FROM_ERROR,
    ),
    RejectedInputTestCase(
        name="origin_branch_other_than_default_rejected",
        branch_name="other-origin-branch",
        variables={"originBranch": "not-the-default-branch"},
        expected_message="origin_branch must be 'main'",
    ),
    RejectedInputTestCase(
        name="origin_branch_empty_string_rejected",
        branch_name="empty-origin-branch",
        variables={"originBranch": ""},
        expected_message="origin_branch must be 'main'",
    ),
]


class TestBranchCreateInputValidation(TestInfrahubApp):
    @pytest.mark.parametrize(
        "test_case",
        [pytest.param(tc, id=tc.name) for tc in REJECTED_INPUT_TEST_CASES],
    )
    async def test_server_owned_input_is_rejected(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: SchemaBranch,
        session_admin: AccountSession,
        client: InfrahubClient,
        service: InfrahubServices,
        test_case: RejectedInputTestCase,
    ) -> None:
        """branched_from and origin_branch are decided by the server, so a client-supplied value is an input error."""
        result = await graphql_mutation(
            query=BRANCH_CREATE,
            db=db,
            service=service,
            branch=default_branch,
            account_session=session_admin,
            variables={"name": test_case.branch_name} | test_case.variables,
        )

        assert result.errors is not None
        assert len(result.errors) == 1
        assert result.errors[0].message == test_case.expected_message

        with pytest.raises(BranchNotFoundError):
            await Branch.get_by_name(db=db, name=test_case.branch_name)

    @pytest.mark.parametrize(
        ("branch_name", "variables"),
        [
            pytest.param("omitted-optional-input", {}, id="optional_input_omitted"),
            pytest.param(
                "null-optional-input",
                {"description": None, "originBranch": None, "branchedFrom": None, "syncWithGit": None},
                id="optional_input_explicitly_null",
            ),
        ],
    )
    async def test_unset_optional_input_falls_back_to_defaults(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        register_core_models_schema: SchemaBranch,
        session_admin: AccountSession,
        client: InfrahubClient,
        service: InfrahubServices,
        branch_name: str,
        variables: dict[str, Any],
    ) -> None:
        """An explicit null says no more than omitting the field, so both must land on the server defaults."""
        result = await graphql_mutation(
            query=BRANCH_CREATE,
            db=db,
            service=service,
            branch=default_branch,
            account_session=session_admin,
            variables={"name": branch_name} | variables,
        )

        assert result.errors is None
        assert result.data
        assert result.data["BranchCreate"]["ok"] is True

        branch = await Branch.get_by_name(db=db, name=branch_name)
        assert isinstance(branch.description, str)
        assert not branch.description
        assert branch.origin_branch == default_branch.name
        assert branch.sync_with_git is True
        assert isinstance(branch.branched_from, str)
        assert branch.branched_from


class TestBranchCreate(TestInfrahubApp):
    async def test_branch_create(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        register_core_models_schema: SchemaBranch,
        session_admin: AccountSession,
        client: InfrahubClient,
        service: InfrahubServices,
    ) -> None:
        query = """
            mutation {
                BranchCreate(data: { name: "branch2", sync_with_git: false, origin_branch: "main" }) {
                    ok
                    object {
                        id
                        name
                        description
                        sync_with_git
                        is_default
                        branched_from
                    }
                }
            }
            """

        result = await graphql_mutation(
            query=query, db=db, service=service, branch=default_branch, account_session=session_admin
        )

        assert result.errors is None
        assert result.data
        assert result.data["BranchCreate"]["ok"] is True
        assert len(result.data["BranchCreate"]["object"]["id"]) == 36  # length of an UUID
        assert result.data["BranchCreate"]["object"]["name"] == "branch2"
        assert not result.data["BranchCreate"]["object"]["description"]
        assert result.data["BranchCreate"]["object"]["sync_with_git"] is False
        assert result.data["BranchCreate"]["object"]["is_default"] is False
        assert result.data["BranchCreate"]["object"]["branched_from"] is not None

        branch2 = await Branch.get_by_name(db=db, name="branch2")
        branch2_schema = registry.schema.get_schema_branch(name=branch2.name)

        assert branch2
        assert branch2_schema

        assert branch2.schema_hash == branch2_schema.get_hash_full()

        # Validate that we can't create a branch with a name that already exist
        default_branch.update_schema_hash()
        gql_params = await prepare_graphql_params(
            db=db,
            branch=default_branch,
            account_session=session_admin,
            service=service,
        )
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )
        assert result.errors
        assert len(result.errors) == 1
        assert "The branch branch2 already exists" in result.errors[0].message

        # Create another branch with different inputs
        query = """
        mutation {
            BranchCreate(data: { name: "branch3", description: "my description" }) {
                ok
                object {
                    id
                    name
                    description
                    sync_with_git
                }
            }
        }
        """
        default_branch.update_schema_hash()
        gql_params = await prepare_graphql_params(
            db=db,
            branch=default_branch,
            account_session=session_admin,
            service=service,
        )
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

        assert result.errors is None
        assert result.data
        assert result.data["BranchCreate"]["ok"] is True
        assert len(result.data["BranchCreate"]["object"]["id"]) == 36  # length of an UUID
        assert result.data["BranchCreate"]["object"]["name"] == "branch3"
        assert result.data["BranchCreate"]["object"]["description"] == "my description"
        assert result.data["BranchCreate"]["object"]["sync_with_git"] is True

    async def test_branch_create_invalid_names(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        register_core_models_schema: SchemaBranch,
        session_admin: AccountSession,
        client: InfrahubClient,
        service: InfrahubServices,
    ) -> None:
        query = """
        mutation($branch_name: String!) {
            BranchCreate(data: { name: $branch_name, sync_with_git: false }) {
                ok
                object {
                    id
                    name
                }
            }
        }
        """

        default_branch.update_schema_hash()
        gql_params = await prepare_graphql_params(
            db=db,
            branch=default_branch,
            account_session=session_admin,
            service=service,
        )
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={"branch_name": "not valid"},
        )

        assert result.errors
        assert len(result.errors) == 1
        assert (
            result.errors[0].message
            == "Branch name contains invalid patterns or characters: disallowed ASCII characters/patterns"
        )

    async def test_branch_create_short_name(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        register_core_models_schema: SchemaBranch,
        session_admin: AccountSession,
        service: InfrahubServices,
    ) -> None:
        query = """
        mutation($branch_name: String!) {
            BranchCreate(data: { name: $branch_name, sync_with_git: false }) {
                ok
                object {
                    id
                    name
                }
            }
        }
        """

        result = await graphql_mutation(
            query=query, db=db, variables={"branch_name": "b"}, account_session=session_admin, service=service
        )
        assert result.errors
        assert len(result.errors) == 1
        assert result.errors[0].message == "invalid field name: String should have at least 3 characters"

    async def test_branch_create_registry(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        car_person_schema: SchemaBranch,
        register_core_models_schema: SchemaBranch,
        session_admin: AccountSession,
        client: InfrahubClient,
        service: InfrahubServices,
    ) -> None:
        query = """
        mutation {
            BranchCreate(data: { name: "branch5", sync_with_git: false }) {
                ok
                object {
                    id
                    name
                    description
                    sync_with_git
                    is_default
                    branched_from
                }
            }
        }
        """

        default_branch.update_schema_hash()
        gql_params = await prepare_graphql_params(
            db=db,
            branch=default_branch,
            account_session=session_admin,
            service=service,
        )
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values={},
        )

        assert result.errors is None
        assert result.data
        assert result.data["BranchCreate"]["ok"] is True

        branch2 = await Branch.get_by_name(db=db, name="branch2")
        assert branch2.active_schema_hash.main == default_branch.active_schema_hash.main

    async def test_branch_create_invalid_origin_branch(
        self,
        db: InfrahubDatabase,
        default_branch: Branch,
        session_admin: AccountSession,
        service: InfrahubServices,
    ) -> None:
        query = """
        mutation AddBranch {
            BranchCreate(data: {
                name: "test1"
                description: "test1 description"
                sync_with_git: false
                origin_branch: "test"
            }) {
                ok
                object {
                    id
                }
            }
        }
        """
        result = await graphql_mutation(
            query=query, db=db, service=service, branch=default_branch, account_session=session_admin
        )

        assert result.errors
        assert len(result.errors) == 1
        assert f"origin_branch must be '{default_branch.name}'" == result.errors[0].message


@pytest.fixture
async def local_services(db: InfrahubDatabase, dependency_provider: Provider) -> AsyncGenerator[InfrahubServices]:
    message_bus = BusRecorder()
    workflow = WorkflowLocalExecution()
    cache = MemoryCache()
    component = await build_worker_component(db=db, cache=cache)

    with (
        override_dependency(build_database, lambda singleton=True: db, dependency_provider=dependency_provider),  # noqa: ARG005
        override_dependency(build_message_bus, lambda: message_bus, dependency_provider=dependency_provider),
        override_dependency(build_component, lambda: component, dependency_provider=dependency_provider),
        override_dependency(build_cache, lambda: cache, dependency_provider=dependency_provider),
        override_workflow(workflow, dependency_provider=dependency_provider),
    ):
        yield await InfrahubServices.new(
            message_bus=message_bus, database=db, workflow=workflow, cache=cache, component=component
        )


async def test_branch_delete(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    local_services: InfrahubServices,
) -> None:
    delete_query = """
    mutation {
        BranchDelete(data: { name: "branch3" }) {
            ok
        }
    }
    """
    delete_before_create = await graphql_mutation(
        query=delete_query, db=db, branch=default_branch, account_session=session_admin, service=local_services
    )

    assert delete_before_create.errors
    assert delete_before_create.errors[0].message == "Branch: branch3 not found."


async def test_branch_delete_merge_failed_rejected(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    local_services: InfrahubServices,
) -> None:
    # A branch left durably in MERGE_FAILED must not be deletable until an administrator recovers it,
    # even when the volatile write-protection cache key is absent (the routine state after a restart or
    # cache flush) and regardless of which branch the request targets. No merge:protected key is set
    # here, so a passing assertion proves the delete block reads the durable branch status rather than
    # the cache key.
    failed_branch = Branch(
        name="merge-failed-branch",
        status=BranchStatus.MERGE_FAILED,
        branched_from=Timestamp().to_string(),
        merge_started_at=Timestamp().to_string(),
    )
    await failed_branch.save(db=db)

    assert await MergeWriteBlocker(cache=local_services.cache).get() is None

    result = await graphql_mutation(
        query='mutation { BranchDelete(data: { name: "merge-failed-branch" }) { ok } }',
        db=db,
        branch=default_branch,
        account_session=session_admin,
        service=local_services,
    )

    assert result.errors
    assert len(result.errors) == 1
    assert result.errors[0].message == MERGE_RECOVERY_REQUIRED_MESSAGE

    # The guard raises before the delete workflow runs, so the branch is left intact for recovery.
    reloaded = await Branch.get_by_name(db=db, name=failed_branch.name)
    assert reloaded.status == BranchStatus.MERGE_FAILED


async def test_branch_delete_is_refused_while_an_apply_of_its_staged_schema_change_stopped(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    local_services: InfrahubServices,
) -> None:
    seeded = await seed_stopped_apply(db=db, cache=local_services.cache, branch_name="stopped-apply", lock_holder=None)

    result = await graphql_mutation(
        query='mutation { BranchDelete(data: { name: "stopped-apply" }) { ok } }',
        db=db,
        branch=default_branch,
        account_session=session_admin,
        service=local_services,
    )

    assert result.errors
    assert [error.message for error in result.errors] == [
        "An apply of the schema change staged on branch 'stopped-apply' stopped before it ended, and no worker holds "
        "its lock. Run 'infrahub recover apply stopped-apply --force' to roll it back."
    ]
    assert (await Branch.get_by_name(db=db, name=seeded.branch_name)).status == BranchStatus.OPEN


REBASE_GRACE_PERIOD_SECONDS = 60
SECONDS_SINCE_A_REBASE_THAT_STOPPED_STARTED = 3600
"""Longer than the grace period, so a rebase that started this long ago and holds no lock reads as stopped."""

STOPPED_WORKER_ID = "task-worker-that-stopped"


@pytest.fixture
def rebase_grace_period() -> Generator[None]:
    with pinned_grace_period(seconds=REBASE_GRACE_PERIOD_SECONDS):
        yield


@pytest.fixture
async def recording_services(
    db: InfrahubDatabase, memory_cache: MemoryCache, workflow_recorder: WorkflowRecorder
) -> InfrahubServices:
    """Services of an active worker whose workflow service keeps each call and runs nothing."""
    return await InfrahubServices.new(
        database=db,
        message_bus=BusRecorder(),
        workflow=workflow_recorder,
        cache=memory_cache,
        component=await build_worker_component(db=db, cache=memory_cache),
    )


@dataclass(frozen=True)
class UnfinishedRebaseCase:
    name: str
    seconds_since_start: int
    """How long before the request the rebase of the branch started."""

    lock_holder: str | None
    """The worker in the token of the rebase lock of the branch, or none when the cache holds no token."""

    expected_message: str
    """The error of a deletion of the branch, in which `{branch_name}` stands for the name of the branch."""


RUNNING_REBASE = UnfinishedRebaseCase(
    name="running_inside_the_grace_period",
    seconds_since_start=0,
    lock_holder=STOPPED_WORKER_ID,
    expected_message="A rebase of branch '{branch_name}' is running. Wait until the rebase task ends, then retry.",
)
STOPPED_REBASE_MESSAGE = (
    "A rebase of branch '{branch_name}' stopped before it ended. The next rebase of the branch ends the stopped "
    "rebase, and so does the merge watcher task, which runs each minute. Then retry."
)
STOPPED_REBASE = UnfinishedRebaseCase(
    name="stopped_with_its_lock_held",
    seconds_since_start=SECONDS_SINCE_A_REBASE_THAT_STOPPED_STARTED,
    lock_holder=STOPPED_WORKER_ID,
    expected_message=STOPPED_REBASE_MESSAGE,
)
STOPPED_REBASE_WITHOUT_LOCK = UnfinishedRebaseCase(
    name="stopped_without_a_lock",
    seconds_since_start=SECONDS_SINCE_A_REBASE_THAT_STOPPED_STARTED,
    lock_holder=None,
    expected_message=STOPPED_REBASE_MESSAGE,
)
SECONDS_FROM_BRANCHED_FROM_TO_THE_START = 60
"""How long before the start of its rebase a branch was created, because a rebase starts later than `branched_from`."""


async def start_rebase(
    db: InfrahubDatabase, cache: MemoryCache, branch_name: str, case: UnfinishedRebaseCase
) -> Branch:
    """Create the branch of the name given and leave it as a rebase that started and has not ended leaves it."""
    branch = await create_branch(
        db=db,
        branch_name=branch_name,
        at=Timestamp().subtract(seconds=case.seconds_since_start + SECONDS_FROM_BRANCHED_FROM_TO_THE_START).to_string(),
    )
    return await start_rebase_of_branch(db=db, cache=cache, branch=branch, case=case)


async def start_rebase_of_branch(
    db: InfrahubDatabase, cache: MemoryCache, branch: Branch, case: UnfinishedRebaseCase
) -> Branch:
    """Leave the branch as a rebase that started and has not ended leaves it, and return it as the database holds it.

    The `branched_from` of the branch must be earlier than the start time of the case.
    """
    await RebaseBranchStateStore(db=db, branch_registry=registry).start(
        branch=branch, at=Timestamp().subtract(seconds=case.seconds_since_start)
    )
    if case.lock_holder is not None:
        await cache.set(
            key=get_lock_cache_key(name=branch.name, namespace=BRANCH_REBASE_LOCK_NAMESPACE),
            value=f"{Timestamp().to_string()}::{case.lock_holder}",
        )
    return await Branch.get_by_name(db=db, name=branch.name)


@dataclass(frozen=True)
class UnfinishedApplyCase:
    name: str
    branch_name: str
    lock_holder: str
    """The worker in the token of the apply lock of the branch."""

    expected_message: str
    """The error of a rebase of the branch."""


RUNNING_APPLY = UnfinishedApplyCase(
    name="running_on_an_active_worker",
    branch_name="apply-running",
    lock_holder=WORKER_IDENTITY,
    expected_message=(
        "An apply of the schema change staged on branch 'apply-running' is running. "
        "Wait until the apply task ends, then retry."
    ),
)
STOPPED_APPLY = UnfinishedApplyCase(
    name="stopped_with_its_lock_held",
    branch_name="apply-stopped",
    lock_holder=STOPPED_WORKER_ID,
    expected_message=(
        "An apply of the schema change staged on branch 'apply-stopped' stopped before it ended. "
        "Run 'infrahub recover apply apply-stopped' to roll it back."
    ),
)


@dataclass(frozen=True)
class RefusedDeletionCase:
    name: str
    branch_name: str
    rebase: UnfinishedRebaseCase


REFUSED_DELETION_CASES = [
    RefusedDeletionCase(name=RUNNING_REBASE.name, branch_name="deletion-during-a-rebase", rebase=RUNNING_REBASE),
    RefusedDeletionCase(name=STOPPED_REBASE.name, branch_name="deletion-after-a-stopped-rebase", rebase=STOPPED_REBASE),
]


class TestMutationsOfABranchWhoseRebaseOrApplyHasNotEnded:
    """The tests share one database, one schema in the registry and one administrator, and each test creates a branch of its own."""

    async def test_branch_rebase_is_refused_while_a_rebase_of_the_branch_runs(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
        rebase_grace_period: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        recording_services: InfrahubServices,
    ) -> None:
        branch_name = "rebase-during-a-rebase"
        started = await start_rebase(db=db, cache=memory_cache, branch_name=branch_name, case=RUNNING_REBASE)

        result = await graphql_mutation(
            query=f'mutation {{ BranchRebase(data: {{ name: "{branch_name}" }}) {{ ok }} }}',
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            service=recording_services,
        )

        assert [error.message for error in result.errors or []] == [
            RUNNING_REBASE.expected_message.format(branch_name=branch_name)
        ]
        assert workflow_recorder.calls == []
        assert (await Branch.get_by_name(db=db, name=branch_name)).model_dump() == started.model_dump()

    async def test_branch_rebase_is_refused_while_a_repository_is_imported_on_the_branch(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
        rebase_grace_period: None,
        workflow_recorder: WorkflowRecorder,
        recording_services: InfrahubServices,
    ) -> None:
        branch = await create_branch(branch_name="rebase-during-an-import", db=db)
        repository = await Node.init(db=db, schema=InfrahubKind.REPOSITORY, branch=branch)
        await repository.new(
            db=db,
            name="devices",
            location="https://git.example.com/devices.git",
            internal_status=RepositoryInternalStatus.ACTIVE.value,
            sync_status=RepositorySyncStatus.SYNCING.value,
        )
        await repository.save(db=db)

        result = await graphql_mutation(
            query=f'mutation {{ BranchRebase(data: {{ name: "{branch.name}" }}) {{ ok }} }}',
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            service=recording_services,
        )

        assert [error.message for error in result.errors or []] == [
            "Cannot rebase branch 'rebase-during-an-import', because the import of these repositories has not finished "
            "on it: 'devices'. Wait for the import, or reimport the current commit if it does not finish. Then retry."
        ]
        assert workflow_recorder.calls == []
        assert (await Branch.get_by_name(db=db, name=branch.name)).status == BranchStatus.OPEN

    async def test_branch_rebase_starts_the_rebase_task_for_a_branch_whose_rebase_stopped(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
        rebase_grace_period: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        recording_services: InfrahubServices,
    ) -> None:
        branch_name = "rebase-after-a-stopped-rebase"
        await start_rebase(db=db, cache=memory_cache, branch_name=branch_name, case=STOPPED_REBASE)

        result = await graphql_mutation(
            query=f'mutation {{ BranchRebase(data: {{ name: "{branch_name}" }}) {{ ok }} }}',
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            service=recording_services,
        )

        assert result.errors is None
        assert result.data == {"BranchRebase": {"ok": True}}
        assert workflow_recorder.calls == [
            {"kind": "execute", "workflow": BRANCH_REBASE, "parameters": {"branch": branch_name}}
        ]

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in (RUNNING_APPLY, STOPPED_APPLY)])
    async def test_branch_rebase_is_refused_until_the_apply_of_the_staged_schema_change_of_the_branch_ended(
        self,
        case: UnfinishedApplyCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
        rebase_grace_period: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        recording_services: InfrahubServices,
    ) -> None:
        await seed_stopped_apply(db=db, cache=memory_cache, branch_name=case.branch_name, lock_holder=case.lock_holder)
        before = await Branch.get_by_name(db=db, name=case.branch_name)

        result = await graphql_mutation(
            query=f'mutation {{ BranchRebase(data: {{ name: "{case.branch_name}" }}) {{ ok }} }}',
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            service=recording_services,
        )

        assert [error.message for error in result.errors or []] == [case.expected_message]
        assert workflow_recorder.calls == []
        assert (await Branch.get_by_name(db=db, name=case.branch_name)).model_dump() == before.model_dump()

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in REFUSED_DELETION_CASES])
    async def test_branch_delete_is_refused_until_the_rebase_of_the_branch_ended(
        self,
        case: RefusedDeletionCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
        rebase_grace_period: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        recording_services: InfrahubServices,
    ) -> None:
        started = await start_rebase(db=db, cache=memory_cache, branch_name=case.branch_name, case=case.rebase)

        result = await graphql_mutation(
            query=f'mutation {{ BranchDelete(data: {{ name: "{case.branch_name}" }}) {{ ok }} }}',
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            service=recording_services,
        )

        assert [error.message for error in result.errors or []] == [
            case.rebase.expected_message.format(branch_name=case.branch_name)
        ]
        assert workflow_recorder.calls == []
        assert (await Branch.get_by_name(db=db, name=case.branch_name)).model_dump() == started.model_dump()

    async def test_branch_delete_is_accepted_once_the_stopped_rebase_of_the_branch_was_ended(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        create_test_admin_scope_class: Node,
        session_admin_scope_class: AccountSession,
        rebase_grace_period: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        recording_services: InfrahubServices,
    ) -> None:
        """The account of the request created the branch, so the deletion needs no permission."""
        branch_name = "deletion-after-the-end-of-a-rebase"
        branch = await _create_branch(branch_name=branch_name, db=db, owner=create_test_admin_scope_class)
        branch.branched_from = (
            Timestamp()
            .subtract(seconds=STOPPED_REBASE.seconds_since_start + SECONDS_FROM_BRANCHED_FROM_TO_THE_START)
            .to_string()
        )
        await branch.save(db=db, user_id=create_test_admin_scope_class.id)
        stopped = await start_rebase_of_branch(db=db, cache=memory_cache, branch=branch, case=STOPPED_REBASE)
        stopped_rebase_ender = build_stopped_rebase_ender(
            db=db,
            cache=memory_cache,
            worker_liveness=recording_services.component,
            grace_period_seconds=REBASE_GRACE_PERIOD_SECONDS,
            refresh_announcer=SilentBranchRefreshAnnouncer(),
        )
        outcome = await stopped_rebase_ender.end_if_stopped(
            branch=stopped, user_id=session_admin_scope_class.account_id
        )
        assert outcome is StoppedRebaseOutcome.STATUS_RESTORED
        assert (await Branch.get_by_name(db=db, name=branch_name)).rebase_started_at is None

        result = await graphql_mutation(
            query=f'mutation {{ BranchDelete(data: {{ name: "{branch_name}" }}) {{ ok }} }}',
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            service=recording_services,
        )

        assert result.errors is None
        assert result.data == {"BranchDelete": {"ok": True}}
        assert workflow_recorder.calls == [
            {
                "kind": "execute",
                "workflow": BRANCH_DELETE,
                "parameters": {"branch": branch_name, "delete_from_git": False},
            }
        ]

    async def test_branch_merge_is_refused_until_the_rebase_of_the_branch_ended(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
        session_admin_scope_class: AccountSession,
        rebase_grace_period: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        recording_services: InfrahubServices,
    ) -> None:
        branch_name = "merge-after-a-stopped-rebase"
        started = await start_rebase(
            db=db, cache=memory_cache, branch_name=branch_name, case=STOPPED_REBASE_WITHOUT_LOCK
        )

        result = await graphql_mutation(
            query=f'mutation {{ BranchMerge(data: {{ name: "{branch_name}" }}) {{ ok }} }}',
            db=db,
            branch=default_branch_scope_class,
            account_session=session_admin_scope_class,
            service=recording_services,
        )

        assert [error.message for error in result.errors or []] == [
            f"A rebase of branch '{branch_name}' is running, or it stopped and Infrahub has not ended it yet. "
            "Request the merge again once the rebase has ended."
        ]
        assert workflow_recorder.calls == []
        assert (await Branch.get_by_name(db=db, name=branch_name)).model_dump() == started.model_dump()


@pytest.mark.parametrize("wait_until_completion", [True, False])
async def test_branch_create_is_refused_during_a_merge_before_any_workflow(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    wait_until_completion: bool,
) -> None:
    workflow = WorkflowRecorder()
    cache = MemoryCache()
    service = await InfrahubServices.new(database=db, message_bus=BusRecorder(), workflow=workflow, cache=cache)
    await MergeWriteBlocker(cache=cache).set(branch="branch-being-merged", state=MergeProtectionState.MERGING)

    result = await graphql_mutation(
        query="""
        mutation($wait_until_completion: Boolean) {
            BranchCreate(
                data: { name: "created-during-a-merge", sync_with_git: false }
                wait_until_completion: $wait_until_completion
            ) { ok }
        }
        """,
        db=db,
        branch=default_branch,
        account_session=session_admin,
        service=service,
        variables={"wait_until_completion": wait_until_completion},
    )

    assert [error.message for error in result.errors or []] == [
        "A merge is currently in progress; writes are temporarily blocked. Please retry shortly."
    ]
    assert workflow.calls == []
    with pytest.raises(BranchNotFoundError, match=r"^Branch: created-during-a-merge not found\.$"):
        await Branch.get_by_name(db=db, name="created-during-a-merge")


async def test_branch_rebase_wrong_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    car_person_schema: SchemaBranch,
    session_admin: AccountSession,
    local_services: InfrahubServices,
) -> None:
    query = """
    mutation {
        BranchRebase(data: { name: "branch2" }) {
            ok
            object {
                id
            }
        }
    }
    """

    default_branch.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db,
        service=local_services,
        branch=default_branch,
        account_session=session_admin,
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors
    assert len(result.errors) == 1
    assert result.errors[0].message == "Branch: branch2 not found."


async def test_branch_update_description(
    db: InfrahubDatabase, base_dataset_02: dict, session_admin: AccountSession, local_services: InfrahubServices
) -> None:
    branch4 = await create_branch(branch_name="branch4", db=db)

    query = """
    mutation {
    BranchUpdate(
        data: {
        name: "branch4",
        description: "testing"
        }
    ) {
        ok
    }
    }
    """

    branch4.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db, branch=branch4, account_session=session_admin, service=local_services
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data
    assert result.data["BranchUpdate"]["ok"] is True

    branch4_updated = await Branch.get_by_name(db=db, name="branch4")

    # The mutation publishes what it saved, so the cache reflects the committed description
    cached_branch4 = registry.branch["branch4"]
    assert cached_branch4.description == "testing"
    assert cached_branch4.description == branch4_updated.description

    assert branch4.updated_at == branch4.created_at
    assert branch4_updated.description == "testing"
    assert branch4.updated_at
    assert branch4_updated.updated_at
    assert branch4_updated.updated_at > branch4.updated_at
    assert branch4_updated.updated_by == session_admin.account_id


async def test_branch_update_leaves_an_unknown_branch_out_of_the_registry(
    db: InfrahubDatabase, base_dataset_02: dict, session_admin: AccountSession, local_services: InfrahubServices
) -> None:
    """A branch this worker has never seen must stay out of the cache, so refresh_branches still creates it.

    `Branch.get_by_name` does not load the schema, so caching it here would leave an entry that the sweep
    treats as already present and never repairs.
    """
    branch5 = await create_branch(branch_name="branch5", db=db)
    # Undo what create_branch cached: this stands in for a branch created on another worker
    del registry.branch[branch5.name]

    query = """
    mutation {
    BranchUpdate(
        data: {
        name: "branch5",
        description: "testing"
        }
    ) {
        ok
    }
    }
    """

    gql_params = await prepare_graphql_params(
        db=db, branch=registry.default_branch, account_session=session_admin, service=local_services
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is None
    assert result.data
    assert result.data["BranchUpdate"]["ok"] is True

    # The write still landed; only the cache was left for the sweep to populate
    assert (await Branch.get_by_name(db=db, name="branch5")).description == "testing"
    assert branch5.name not in registry.branch


async def test_branch_merge_wrong_branch(
    db: InfrahubDatabase,
    base_dataset_02: dict[str, Any],
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    local_services: InfrahubServices,
) -> None:
    branch1 = await Branch.get_by_name(db=db, name="branch1")

    query = """
    mutation {
        BranchMerge(data: { name: "branch99" }) {
            ok
            object {
                id
            }
        }
    }
    """

    branch1.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db, branch=branch1, account_session=session_admin, service=local_services
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors
    assert len(result.errors) == 1
    assert result.errors[0].message == "Branch: branch99 not found."


@pytest.mark.parametrize("wait_until_completion", [True, False])
async def test_branch_merge_of_the_default_branch_is_refused_before_any_workflow(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    wait_until_completion: bool,
) -> None:
    workflow = WorkflowRecorder()
    service = await InfrahubServices.new(database=db, message_bus=BusRecorder(), workflow=workflow, cache=MemoryCache())

    result = await graphql_mutation(
        query="""
        mutation($wait_until_completion: Boolean) {
            BranchMerge(data: { name: "main" }, wait_until_completion: $wait_until_completion) { ok }
        }
        """,
        db=db,
        branch=default_branch,
        account_session=session_admin,
        service=service,
        variables={"wait_until_completion": wait_until_completion},
    )

    assert [error.message for error in result.errors or []] == ["Unable to merge the branch 'main' into itself"]
    assert workflow.calls == []
    assert (await Branch.get_by_name(db=db, name=default_branch.name)).status is BranchStatus.OPEN


async def test_branch_merge_need_upgrade_rebase(
    db: InfrahubDatabase,
    base_dataset_02: dict[str, Any],
    register_core_models_schema: SchemaBranch,
    session_admin: AccountSession,
    local_services: InfrahubServices,
) -> None:
    branch = await create_branch(db=db, branch_name="branch_to_upgrade")
    branch.status = BranchStatus.NEED_UPGRADE_REBASE
    await branch.save(db=db)

    query = """
    mutation {
        BranchMerge(data: { name: "branch_to_upgrade" }) {
            ok
            object {
                id
            }
        }
    }
    """

    gql_params = await prepare_graphql_params(
        db=db, branch=branch, account_session=session_admin, service=local_services
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors
    assert len(result.errors) == 1
    assert result.errors[0].message == "Cannot merge branch 'branch_to_upgrade' with status 'NEED_UPGRADE_REBASE'"


async def test_branch_merge_with_conflict_fails(
    db: InfrahubDatabase,
    car_person_schema: SchemaBranch,
    car_camry_main: Node,
    session_admin: AccountSession,
    local_services: InfrahubServices,
) -> None:
    query = """
    mutation {
        BranchMerge(data: { name: "branch2" }) {
            ok
            object {
                id
            }
        }
    }
    """

    branch2 = await create_branch(db=db, branch_name="branch2")
    car_main = await NodeManager.get_one(db=db, id=car_camry_main.id)
    car_main.name.value += "-main"
    await car_main.save(db=db)
    car_branch = await NodeManager.get_one(db=db, branch=branch2, id=car_camry_main.id)
    car_branch.name.value += "-branch"
    await car_branch.save(db=db)

    branch2.update_schema_hash()
    gql_params = await prepare_graphql_params(
        db=db, branch=branch2, account_session=session_admin, service=local_services
    )
    result = await graphql(
        schema=gql_params.schema,
        source=query,
        context_value=gql_params.context,
        root_value=None,
        variable_values={},
    )

    assert result.errors is not None
    assert [error.message for error in result.errors] == [
        "Branch branch2 contains conflicts with the default branch. Please create a Proposed Change to resolve the "
        "conflicts or manually update them before merging."
    ]
    # The refusal type is what keeps its traceback out of the task log of the merge.
    assert type(result.errors[0].original_error) is MergeRefusedError


async def _create_branch(branch_name: str, db: InfrahubDatabase, owner: Node) -> Branch:
    branch = Branch(name=branch_name, status=BranchStatus.OPEN, hierarchy_level=2, is_default=False)
    origin_schema = registry.schema.get_schema_branch(name=branch.origin_branch)
    registry.schema.set_schema_branch(name=branch.name, schema=origin_schema.duplicate(name=branch.name))
    branch.update_schema_hash()
    await branch.save(db=db, user_id=owner.id)
    registry.branch[branch.name] = branch
    return branch


async def test_branch_delete_own_branch_succeeds(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    local_services: InfrahubServices,
) -> None:
    """A user who created a branch can delete it without any elevated permissions."""
    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="delete-own-branch-user", account_type="User", password="TestPassword123!")
    await account.save(db=db)
    session = AccountSession(authenticated=True, auth_type=AuthType.API, account_id=account.id)

    await _create_branch(branch_name="test-own-branch", db=db, owner=account)

    with patch.object(local_services.workflow, "execute_workflow", new=AsyncMock(return_value=None)):
        delete_result = await graphql_mutation(
            query='mutation { BranchDelete(data: { name: "test-own-branch" }) { ok } }',
            db=db,
            branch=default_branch,
            account_session=session,
            service=local_services,
        )
    assert delete_result.errors is None
    assert delete_result.data
    assert delete_result.data["BranchDelete"]["ok"] is True


async def test_branch_delete_retries_a_branch_left_deleting(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    first_account: Node,
    session_first_account: AccountSession,
    local_services: InfrahubServices,
) -> None:
    """A delete that failed part way through can be retried.

    The first attempt leaves the branch in DELETING, which the default branch lookup hides. Without
    accepting that status the retry would report the branch as missing and its data would be unreachable.
    """
    branch = await _create_branch(branch_name="stuck-deleting-branch", db=db, owner=first_account)
    branch.status = BranchStatus.DELETING
    await branch.save(db=db)

    with patch.object(local_services.workflow, "execute_workflow", new=AsyncMock(return_value=None)):
        delete_result = await graphql_mutation(
            query='mutation { BranchDelete(data: { name: "stuck-deleting-branch" }) { ok } }',
            db=db,
            branch=default_branch,
            account_session=session_first_account,
            service=local_services,
        )

    assert delete_result.errors is None
    assert delete_result.data
    assert delete_result.data["BranchDelete"]["ok"] is True


async def test_branch_delete_others_branch_denied(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    local_services: InfrahubServices,
) -> None:
    """A user without DELETE_BRANCH permission cannot delete a branch they did not create."""
    owner = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await owner.new(db=db, name="branch-creator-user", account_type="User", password="OwnerPassword123!")
    await owner.save(db=db)

    other = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await other.new(db=db, name="branch-non-owner-user", account_type="User", password="OtherPassword123!")
    await other.save(db=db)
    other_session = AccountSession(authenticated=True, auth_type=AuthType.API, account_id=other.id)

    await _create_branch(branch_name="test-others-branch", db=db, owner=owner)

    delete_result = await graphql_mutation(
        query='mutation { BranchDelete(data: { name: "test-others-branch" }) { ok } }',
        db=db,
        branch=default_branch,
        account_session=other_session,
        service=local_services,
    )
    assert delete_result.errors
    assert "You are not allowed to delete a branch you did not create" in delete_result.errors[0].message

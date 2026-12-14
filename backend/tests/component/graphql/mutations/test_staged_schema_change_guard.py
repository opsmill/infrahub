"""The merges of a branch and the dropdown and enum mutations on it, while a schema change is staged on the branch."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.components import ComponentType
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreProposedChange
from infrahub.core.registry import registry
from infrahub.core.schema_change.factory import build_schema_change_repository
from infrahub.core.timestamp import Timestamp
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.services import InfrahubServices
from infrahub.services.component import InfrahubComponent
from infrahub.workflows.catalogue import BRANCH_MERGE_MUTATION, PROPOSED_CHANGE_MERGE
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.graphql import graphql
from tests.helpers.schema_change import build_seeded_operations

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.auth.session import AccountSession
    from infrahub.database import InfrahubDatabase

STAGING_ACCOUNT_ID = "9d1f4f0e-0f8c-4a0f-8a3c-2b1f6f0e7d55"
REFUSAL = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard, or retry with force set to true."
)
UPDATE_REFUSAL = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard, or merge the proposed change with CoreProposedChangeMerge(force: true) or "
    "BranchMerge(force: true)."
)
KIND = "TestChoice"
DROPDOWN_ATTRIBUTE = "temperature_scale"
ENUM_ATTRIBUTE = "status"
STAGED_BRANCH = "staged-choices"
UNSTAGED_BRANCH = "unstaged-choices"

BRANCH_MERGE = """
mutation($name: String!, $force: Boolean) {
    BranchMerge(data: {name: $name}, force: $force) {
        ok
    }
}
"""
PROPOSED_CHANGE_MERGE_MUTATION = """
mutation($id: String!, $force: Boolean) {
    CoreProposedChangeMerge(data: {id: $id}, force: $force) {
        ok
    }
}
"""
PROPOSED_CHANGE_UPDATE_TO_MERGED = """
mutation($id: String!) {
    CoreProposedChangeUpdate(data: {id: $id, state: {value: "merged"}}) {
        ok
    }
}
"""
DROPDOWN_ADD = """
mutation($force: Boolean) {
    SchemaDropdownAdd(
        data: {kind: "TestChoice", attribute: "temperature_scale", dropdown: "fahrenheit", label: "Fahrenheit"},
        force: $force
    ) {
        ok
    }
}
"""
DROPDOWN_REMOVE = """
mutation($force: Boolean) {
    SchemaDropdownRemove(data: {kind: "TestChoice", attribute: "temperature_scale", dropdown: "fahrenheit"}, force: $force) {
        ok
    }
}
"""
ENUM_ADD = """
mutation($force: Boolean) {
    SchemaEnumAdd(data: {kind: "TestChoice", attribute: "status", enum: "standby"}, force: $force) {
        ok
    }
}
"""
ENUM_REMOVE = """
mutation($force: Boolean) {
    SchemaEnumRemove(data: {kind: "TestChoice", attribute: "status", enum: "standby"}, force: $force) {
        ok
    }
}
"""


class MergePath(StrEnum):
    BRANCH_MERGE = "branch-merge"
    PROPOSED_CHANGE_MERGE = "proposed-change-merge"
    PROPOSED_CHANGE_UPDATE = "proposed-change-update"


@dataclass(frozen=True)
class MutationOutcome:
    data: dict[str, Any] | None
    errors: list[str]


@dataclass(frozen=True)
class MergeTarget:
    branch_name: str
    proposed_change_id: str
    proposed_change_name: str


class GuardEnvironment:
    """Runs the mutations of the tests as an administrator, with a workflow recorder that runs no workflow."""

    def __init__(
        self,
        *,
        db: InfrahubDatabase,
        default_branch: Branch,
        account_session: AccountSession,
        service: InfrahubServices,
        workflow: WorkflowRecorder,
    ) -> None:
        self.db = db
        self.default_branch = default_branch
        self.account_session = account_session
        self.service = service
        self.workflow = workflow

    async def create_branch(self, *, name: str, staged: bool) -> str | None:
        """Create a branch, and stage a schema change on it when `staged`; return the ID of the staged change."""
        await create_branch(db=self.db, branch_name=name)
        if not staged:
            return None
        result = await build_schema_change_repository(db=self.db).stage_schema_change(
            branch=name,
            operations=build_seeded_operations(nbr_operations=2),
            at=Timestamp(),
            user_id=STAGING_ACCOUNT_ID,
        )
        assert result is not None, f"The staging on the branch {name} wrote nothing"
        return result.schema_change_id

    async def create_merge_target(self, *, branch_name: str, name: str) -> MergeTarget:
        proposed_change = await Node.init(db=self.db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=self.db, name=name, destination_branch="main", source_branch=branch_name, state="open"
        )
        await proposed_change.save(db=self.db)
        return MergeTarget(branch_name=branch_name, proposed_change_id=proposed_change.id, proposed_change_name=name)

    async def read_staged_id(self, *, branch_name: str) -> str | None:
        staged = await build_schema_change_repository(db=self.db).get_staged_schema_change(branch=branch_name)
        return None if staged is None else str(staged.schema_change.uuid)

    async def read_proposed_change_state(self, *, proposed_change_id: str) -> ProposedChangeState:
        proposed_change = await NodeManager.get_one(
            db=self.db, id=proposed_change_id, kind=CoreProposedChange, raise_on_error=True
        )
        return ProposedChangeState(proposed_change.state.value.value)

    async def run(self, *, query: str, branch_name: str, variables: dict[str, JsonValue]) -> MutationOutcome:
        self.workflow.reset()
        branch = await Branch.get_by_name(db=self.db, name=branch_name)
        branch.update_schema_hash()
        gql_params = await prepare_graphql_params(
            db=self.db, branch=branch, account_session=self.account_session, service=self.service
        )
        result = await graphql(
            schema=gql_params.schema,
            source=query,
            context_value=gql_params.context,
            root_value=None,
            variable_values=variables,
        )
        return MutationOutcome(data=result.data, errors=[error.message for error in result.errors or []])

    async def merge(self, *, path: MergePath, target: MergeTarget, force: bool | None) -> MutationOutcome:
        match path:
            case MergePath.BRANCH_MERGE:
                return await self.run(
                    query=BRANCH_MERGE,
                    branch_name=self.default_branch.name,
                    variables={"name": target.branch_name, "force": force},
                )
            case MergePath.PROPOSED_CHANGE_MERGE:
                return await self.run(
                    query=PROPOSED_CHANGE_MERGE_MUTATION,
                    branch_name=self.default_branch.name,
                    variables={"id": target.proposed_change_id, "force": force},
                )
            case MergePath.PROPOSED_CHANGE_UPDATE:
                assert force is None, "The update of a proposed change takes no force"
                return await self.run(
                    query=PROPOSED_CHANGE_UPDATE_TO_MERGED,
                    branch_name=self.default_branch.name,
                    variables={"id": target.proposed_change_id},
                )

    def merge_calls(self, *, path: MergePath, target: MergeTarget, force: bool) -> list[dict[str, Any]]:
        """Return the workflow calls that an accepted merge on `path` makes, which pass `force` on to the merge."""
        if path == MergePath.BRANCH_MERGE:
            return [
                {
                    "kind": "execute",
                    "workflow": BRANCH_MERGE_MUTATION,
                    "parameters": {"branch": target.branch_name, "force": force},
                }
            ]
        return [
            {
                "kind": "execute",
                "workflow": PROPOSED_CHANGE_MERGE,
                "parameters": {
                    "proposed_change_id": target.proposed_change_id,
                    "proposed_change_name": target.proposed_change_name,
                    "force": force,
                },
            }
        ]

    def read_list(self, *, branch_name: str, attribute: str) -> list[str]:
        attribute_schema = registry.schema.get_schema_branch(name=branch_name).get(name=KIND).get_attribute(attribute)
        if attribute == DROPDOWN_ATTRIBUTE:
            return [choice.name for choice in attribute_schema.choices or []]
        return list(attribute_schema.enum or [])


@pytest.fixture(scope="class")
async def environment(
    db: InfrahubDatabase,
    default_permission_backend_scope_class: None,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: None,
    choices_schema_scope_class: None,
    session_admin_scope_class: AccountSession,
) -> GuardEnvironment:
    cache = MemoryCache()
    bus = BusRecorder()
    workflow = WorkflowRecorder()
    service = await InfrahubServices.new(
        database=db,
        message_bus=bus,
        cache=cache,
        event=MemoryInfrahubEvent(),
        workflow=workflow,
        component_type=ComponentType.API_SERVER,
        component=InfrahubComponent(cache=cache, db=db, message_bus=bus, component_type=ComponentType.API_SERVER),
    )
    return GuardEnvironment(
        db=db,
        default_branch=default_branch_scope_class,
        account_session=session_admin_scope_class,
        service=service,
        workflow=workflow,
    )


@dataclass(frozen=True)
class ListChangeCase:
    name: str
    query: str
    attribute: str
    refused_force: bool | None
    """The force that the refused request sends; none sends the argument as null."""

    expected_list: list[str]
    """The list of the attribute after the change is accepted."""


LIST_CHANGE_CASES: list[ListChangeCase] = [
    ListChangeCase(
        name="dropdown-add",
        query=DROPDOWN_ADD,
        attribute=DROPDOWN_ATTRIBUTE,
        refused_force=None,
        expected_list=["fahrenheit", "celsius"],
    ),
    ListChangeCase(
        name="dropdown-remove",
        query=DROPDOWN_REMOVE,
        attribute=DROPDOWN_ATTRIBUTE,
        refused_force=False,
        expected_list=["celsius"],
    ),
    ListChangeCase(
        name="enum-add",
        query=ENUM_ADD,
        attribute=ENUM_ATTRIBUTE,
        refused_force=False,
        expected_list=["active", "passive", "standby"],
    ),
    ListChangeCase(
        name="enum-remove",
        query=ENUM_REMOVE,
        attribute=ENUM_ATTRIBUTE,
        refused_force=False,
        expected_list=["active", "passive"],
    ),
]
"""In the order the tests run them: each removal removes what the addition before it added."""


class TestStagedSchemaChangeGuard:
    """The branches of one class: the list changes of a case start from the lists that the case before it left.

    The workflow recorder runs no merge, so the branches stay open for every test.
    """

    @pytest.fixture(scope="class")
    async def staged_branch(self, environment: GuardEnvironment) -> str:
        staged_id = await environment.create_branch(name=STAGED_BRANCH, staged=True)
        assert staged_id is not None
        return staged_id

    @pytest.fixture(scope="class")
    async def unstaged_branch(self, environment: GuardEnvironment) -> None:
        await environment.create_branch(name=UNSTAGED_BRANCH, staged=False)

    @pytest.fixture(scope="class")
    async def refused_target(self, environment: GuardEnvironment, staged_branch: str) -> MergeTarget:
        """A proposed change of the staged branch, which each refused merge leaves open."""
        return await environment.create_merge_target(branch_name=STAGED_BRANCH, name="pc-refused")

    @pytest.mark.parametrize("path", list(MergePath))
    async def test_merge_is_refused_without_force_and_leaves_the_proposed_change_open(
        self, environment: GuardEnvironment, staged_branch: str, refused_target: MergeTarget, path: MergePath
    ) -> None:
        outcome = await environment.merge(
            path=path, target=refused_target, force=None if path == MergePath.PROPOSED_CHANGE_UPDATE else False
        )

        expected = UPDATE_REFUSAL if path == MergePath.PROPOSED_CHANGE_UPDATE else REFUSAL
        assert outcome.errors == [expected.format(branch=STAGED_BRANCH)]
        staged = await build_schema_change_repository(db=environment.db).get_staged_schema_change(branch=STAGED_BRANCH)
        assert staged is not None
        details = [staged_branch, staged.schema_change.created_by, staged.schema_change.created_at]
        assert [detail for detail in details if detail in outcome.errors[0]] == []
        assert environment.workflow.calls == []
        assert (
            await environment.read_proposed_change_state(proposed_change_id=refused_target.proposed_change_id)
            is ProposedChangeState.OPEN
        )
        assert await environment.read_staged_id(branch_name=STAGED_BRANCH) == staged_branch

    @pytest.mark.parametrize("path", [MergePath.BRANCH_MERGE, MergePath.PROPOSED_CHANGE_MERGE])
    async def test_merge_with_force_is_accepted_and_the_change_stays_staged(
        self, environment: GuardEnvironment, staged_branch: str, refused_target: MergeTarget, path: MergePath
    ) -> None:
        target = (
            refused_target
            if path == MergePath.BRANCH_MERGE
            else await environment.create_merge_target(branch_name=STAGED_BRANCH, name=f"pc-forced-{path.value}")
        )

        outcome = await environment.merge(path=path, target=target, force=True)

        assert outcome.errors == []
        assert environment.workflow.calls == environment.merge_calls(path=path, target=target, force=True)
        assert await environment.read_staged_id(branch_name=STAGED_BRANCH) == staged_branch

    async def test_update_to_merged_without_a_staged_change_is_accepted(
        self, environment: GuardEnvironment, unstaged_branch: None
    ) -> None:
        target = await environment.create_merge_target(branch_name=UNSTAGED_BRANCH, name="pc-unstaged")

        outcome = await environment.merge(path=MergePath.PROPOSED_CHANGE_UPDATE, target=target, force=None)

        assert outcome.errors == []
        assert environment.workflow.calls == environment.merge_calls(
            path=MergePath.PROPOSED_CHANGE_UPDATE, target=target, force=False
        )

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in LIST_CHANGE_CASES])
    async def test_list_change_is_refused_without_force_and_accepted_with_it(
        self, environment: GuardEnvironment, staged_branch: str, case: ListChangeCase
    ) -> None:
        list_before = environment.read_list(branch_name=STAGED_BRANCH, attribute=case.attribute)

        refused = await environment.run(
            query=case.query, branch_name=STAGED_BRANCH, variables={"force": case.refused_force}
        )

        assert refused.errors == [REFUSAL.format(branch=STAGED_BRANCH)]
        assert environment.read_list(branch_name=STAGED_BRANCH, attribute=case.attribute) == list_before

        forced = await environment.run(query=case.query, branch_name=STAGED_BRANCH, variables={"force": True})

        assert forced.errors == []
        assert environment.read_list(branch_name=STAGED_BRANCH, attribute=case.attribute) == case.expected_list
        assert await environment.read_staged_id(branch_name=STAGED_BRANCH) == staged_branch

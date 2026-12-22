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
from infrahub.graphql.initialization import prepare_graphql_params
from infrahub.proposed_change.constants import ProposedChangeState
from infrahub.services import InfrahubServices
from infrahub.services.component import InfrahubComponent
from tests.adapters.cache import MemoryCache
from tests.adapters.event import MemoryInfrahubEvent
from tests.adapters.message_bus import BusRecorder
from tests.adapters.workflow import WorkflowRecorder
from tests.helpers.graphql import graphql
from tests.helpers.schema_change import read_staged_id, stage_seeded_change

if TYPE_CHECKING:
    from pydantic import JsonValue

    from infrahub.auth.session import AccountSession
    from infrahub.database import InfrahubDatabase

REFUSAL = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard, or retry with force set to true."
)
BRANCH_MERGE_REFUSAL = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the branch."
)
PROPOSED_CHANGE_MERGE_REFUSAL = (
    "A schema change is staged on branch '{branch}'. Apply it with SchemaChangeStagedApply or discard it with "
    "SchemaChangeStagedDiscard before you merge the proposed change."
)
KIND = "TestChoice"
STORED_KINDS = ["BaseChoice", KIND]
DROPDOWN_ATTRIBUTE = "temperature_scale"
ENUM_ATTRIBUTE = "status"
STAGED_BRANCH = "staged-choices"

BRANCH_MERGE = """
mutation($name: String!) {
    BranchMerge(data: {name: $name}) {
        ok
    }
}
"""
PROPOSED_CHANGE_MERGE_MUTATION = """
mutation($id: String!) {
    CoreProposedChangeMerge(data: {id: $id}) {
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

    async def create_staged_branch(self, *, name: str) -> str:
        """Create a branch with a staged schema change, and return the ID of the staged change."""
        await create_branch(db=self.db, branch_name=name)
        return (await stage_seeded_change(db=self.db, branch_name=name)).schema_change_id

    async def create_merge_target(self, *, branch_name: str, name: str) -> MergeTarget:
        proposed_change = await Node.init(db=self.db, schema=InfrahubKind.PROPOSEDCHANGE)
        await proposed_change.new(
            db=self.db, name=name, destination_branch="main", source_branch=branch_name, state="open"
        )
        await proposed_change.save(db=self.db)
        return MergeTarget(branch_name=branch_name, proposed_change_id=proposed_change.id, proposed_change_name=name)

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

    async def merge(self, *, path: MergePath, target: MergeTarget) -> MutationOutcome:
        match path:
            case MergePath.BRANCH_MERGE:
                return await self.run(
                    query=BRANCH_MERGE, branch_name=self.default_branch.name, variables={"name": target.branch_name}
                )
            case MergePath.PROPOSED_CHANGE_MERGE:
                return await self.run(
                    query=PROPOSED_CHANGE_MERGE_MUTATION,
                    branch_name=self.default_branch.name,
                    variables={"id": target.proposed_change_id},
                )
            case MergePath.PROPOSED_CHANGE_UPDATE:
                return await self.run(
                    query=PROPOSED_CHANGE_UPDATE_TO_MERGED,
                    branch_name=self.default_branch.name,
                    variables={"id": target.proposed_change_id},
                )

    async def read_lists(self, *, branch_name: str, attribute: str) -> tuple[list[str], list[str]]:
        """Return the list of the attribute in the schema registry and in the stored schema of the branch."""
        attribute_schema = registry.schema.get_schema_branch(name=branch_name).get(name=KIND).get_attribute(attribute)
        stored_attribute = await registry.manager.get_one(
            db=self.db, id=attribute_schema.get_id(), branch=branch_name, raise_on_error=True
        )
        is_dropdown = attribute == DROPDOWN_ATTRIBUTE
        stored_list = stored_attribute.get_attribute(name="choices" if is_dropdown else "enum").value
        assert isinstance(stored_list, list)
        if is_dropdown:
            return [choice.name for choice in attribute_schema.choices or []], [
                choice["name"] for choice in stored_list
            ]
        return list(attribute_schema.enum or []), stored_list


@pytest.fixture(scope="class")
async def environment(
    db: InfrahubDatabase,
    default_permission_backend_scope_class: None,
    default_branch_scope_class: Branch,
    register_core_models_schema_scope_class: None,
    choices_schema_scope_class: None,
    session_admin_scope_class: AccountSession,
) -> GuardEnvironment:
    """Store the kinds that the mutations change, so that each test can check that a refused change is not stored."""
    await registry.schema.load_schema_to_db(
        schema=registry.schema.get_schema_branch(name=default_branch_scope_class.name),
        branch=default_branch_scope_class,
        db=db,
        limit=STORED_KINDS,
    )
    default_branch_scope_class.update_schema_hash()
    await default_branch_scope_class.save(db=db)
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
    async def staged_change_id(self, environment: GuardEnvironment) -> str:
        """The ID of the schema change staged on the branch that the class creates."""
        return await environment.create_staged_branch(name=STAGED_BRANCH)

    @pytest.fixture(scope="class")
    async def refused_target(self, environment: GuardEnvironment, staged_change_id: str) -> MergeTarget:
        """A proposed change of the staged branch, which each refused merge leaves open."""
        return await environment.create_merge_target(branch_name=STAGED_BRANCH, name="pc-refused")

    @pytest.mark.parametrize("path", list(MergePath))
    async def test_merge_is_refused_and_leaves_the_proposed_change_open(
        self, environment: GuardEnvironment, staged_change_id: str, refused_target: MergeTarget, path: MergePath
    ) -> None:
        outcome = await environment.merge(path=path, target=refused_target)

        expected = BRANCH_MERGE_REFUSAL if path == MergePath.BRANCH_MERGE else PROPOSED_CHANGE_MERGE_REFUSAL
        assert outcome.errors == [expected.format(branch=STAGED_BRANCH)]
        assert environment.workflow.calls == []
        assert (
            await environment.read_proposed_change_state(proposed_change_id=refused_target.proposed_change_id)
            is ProposedChangeState.OPEN
        )
        assert await read_staged_id(db=environment.db, branch_name=STAGED_BRANCH) == staged_change_id

    @pytest.mark.parametrize("case", [pytest.param(case, id=case.name) for case in LIST_CHANGE_CASES])
    async def test_list_change_is_refused_without_force_and_accepted_with_it(
        self, environment: GuardEnvironment, staged_change_id: str, case: ListChangeCase
    ) -> None:
        lists_before = await environment.read_lists(branch_name=STAGED_BRANCH, attribute=case.attribute)

        refused = await environment.run(
            query=case.query, branch_name=STAGED_BRANCH, variables={"force": case.refused_force}
        )

        assert refused.errors == [REFUSAL.format(branch=STAGED_BRANCH)]
        assert await environment.read_lists(branch_name=STAGED_BRANCH, attribute=case.attribute) == lists_before

        forced = await environment.run(query=case.query, branch_name=STAGED_BRANCH, variables={"force": True})

        assert forced.errors == []
        assert await environment.read_lists(branch_name=STAGED_BRANCH, attribute=case.attribute) == (
            case.expected_list,
            case.expected_list,
        )
        assert await read_staged_id(db=environment.db, branch_name=STAGED_BRANCH) == staged_change_id

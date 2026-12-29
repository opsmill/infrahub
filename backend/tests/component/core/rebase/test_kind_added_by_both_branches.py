"""The rebase of a branch that added the same kinds as the default branch, run by its orchestrator."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, override

import pytest

from infrahub.core.branch import Branch
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.rebase.errors import RebaseRolledBackError
from infrahub.core.rebase.protocols import StepApplier
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.database.validation import verify_graph
from tests.component.core.merge.helpers import merge_branch
from tests.component.core.rebase.helpers import (
    USER_ID,
    build_context,
    build_orchestrator,
    read_hash_of_schema_in_database,
    replace_collaborators,
)
from tests.helpers.branch_state import read_branch_state
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file, without_menu_value

if TYPE_CHECKING:
    from collections.abc import Sequence

    from fast_depends import Provider

    from infrahub.context import InfrahubContext
    from infrahub.core.merge.schema_gate import MergeSchemaGateResult
    from infrahub.core.models import SchemaDiff
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder

NAME = {"name": "name", "kind": "Text"}
SERIAL = {"name": "serial", "kind": "Text", "optional": True}
DEVICE = "Device"
RACK_OF_THE_DEFAULT_BRANCH = "rack-of-the-default-branch"
RACK_OF_THE_BRANCH = "rack-of-the-branch"
CHANGED_LABEL = "Changed on the default branch"


@dataclass(frozen=True)
class SameKindCase:
    """A branch that added a generic, and a node kind that inherits from it, with the definitions of the default branch.

    The definitions set no menu value, so the database stores another value than the one submitted.
    """

    name: str
    is_default_branch_first: bool
    adds_relationship: bool
    """Whether the branch gave another kind a relationship to the kind, which a step of the rebase plans."""

    @property
    def suffix(self) -> str:
        """The end of the name of each kind, because the cases share one database."""
        return self.name.title().replace("_", "")

    @property
    def rack(self) -> str:
        return f"TestingRack{self.suffix}"

    @property
    def generic(self) -> str:
        return f"TestingAsset{self.suffix}"

    @property
    def device(self) -> str:
        return f"Testing{DEVICE}{self.suffix}"


DEFAULT_BRANCH_FIRST = SameKindCase(name="default_branch_first", is_default_branch_first=True, adds_relationship=True)
BRANCH_FIRST = SameKindCase(name="branch_first", is_default_branch_first=False, adds_relationship=False)
CASES = [pytest.param(case, id=case.name) for case in (DEFAULT_BRANCH_FIRST, BRANCH_FIRST)]


class StepsFailedError(Exception):
    """The error of the steps of a rebase that did nothing."""


class FailingStepApplier(StepApplier):
    @override
    async def apply(
        self, *, gate_result: MergeSchemaGateResult, merge_at: Timestamp, context: InfrahubContext, user_id: str
    ) -> SchemaDiff | None:
        raise StepsFailedError("The steps failed")


def _build_failing_step_applier(*, branched_from: Timestamp) -> StepApplier:
    return FailingStepApplier()


async def _create_rack(db: InfrahubDatabase, branch: Branch, case: SameKindCase, name: str) -> Node:
    rack = await Node.init(db=db, schema=case.rack, branch=branch)
    await rack.new(db=db, name=name)
    await rack.save(db=db)
    return rack


async def _read_ids(db: InfrahubDatabase, branch: Branch, case: SameKindCase) -> dict[str, list[str]]:
    """Return the ID of each stored definition of the kind and of the generic that a read of the branch returns."""
    return {
        kind: [
            stored.id
            for stored in await NodeManager.query(db=db, schema=schema_kind, branch=branch)
            if f"{stored.get_attribute(name='namespace').value}{stored.get_attribute(name='name').value}" == kind
        ]
        for kind, schema_kind in ((case.rack, "SchemaNode"), (case.generic, "SchemaGeneric"))
    }


async def _read_rack_names(db: InfrahubDatabase, branch: Branch, case: SameKindCase) -> list[str]:
    racks = await NodeManager.query(db=db, schema=case.rack, branch=branch)
    return sorted(rack.get_attribute(name="name").value for rack in racks)


def _labels(branch: Branch, case: SameKindCase) -> list[str | None]:
    schema = registry.schema.get_schema_branch(name=branch.name)
    return [schema.get(name=kind, duplicate=False).label for kind in (case.rack, case.generic)]


class TestRebaseOfABranchThatAddedTheKindsOfTheDefaultBranch:
    """The tests share one database and run in order: a rebase that fails, the rebase, a second rebase, then the merge."""

    @pytest.fixture(scope="class")
    async def branches(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, register_core_schema_db_scope_class: None
    ) -> None:
        main = default_branch_scope_class
        for case in (DEFAULT_BRANCH_FIRST, BRANCH_FIRST):
            await self._load(db=db, branch=main, nodes=[kind_definition(f"{DEVICE}{case.suffix}", attributes=[NAME])])
            branch = await create_branch(db=db, branch_name=case.name)
            for changed_branch in (main, branch) if case.is_default_branch_first else (branch, main):
                await self._load(
                    db=db,
                    branch=changed_branch,
                    nodes=[
                        without_menu_value(
                            kind_definition(f"Rack{case.suffix}", attributes=[NAME], inherit_from=[case.generic])
                        )
                    ],
                    generics=[without_menu_value(kind_definition(f"Asset{case.suffix}", attributes=[SERIAL]))],
                )
            await _create_rack(db=db, branch=main, case=case, name=RACK_OF_THE_DEFAULT_BRANCH)
            rack = await _create_rack(db=db, branch=branch, case=case, name=RACK_OF_THE_BRANCH)
            if case.adds_relationship:
                relationship = {"name": "rack", "peer": case.rack, "cardinality": "one", "optional": True}
                device_schema = kind_definition(f"{DEVICE}{case.suffix}", relationships=[relationship])
                await self._load(db=db, branch=branch, nodes=[device_schema])
                device = await Node.init(db=db, schema=case.device, branch=branch)
                await device.new(db=db, name="atl1-edge1", rack=rack)
                await device.save(db=db)

    async def _load(
        self, db: InfrahubDatabase, branch: Branch, nodes: Sequence[dict], generics: Sequence[dict] = ()
    ) -> None:
        await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(*nodes, generics=generics)))

    async def _assert_branch_has_the_kinds_of_the_default_branch(
        self, db: InfrahubDatabase, default_branch: Branch, case: SameKindCase
    ) -> None:
        """Assert that the branch stores one definition of each kind, the one of the default branch, and that its data is readable."""
        branch = await Branch.get_by_name(db=db, name=case.name)
        ids = await _read_ids(db=db, branch=default_branch, case=case)
        assert [len(ids_of_kind) for ids_of_kind in ids.values()] == [1, 1]
        assert await _read_ids(db=db, branch=branch, case=case) == ids
        schema = registry.schema.get_schema_branch(name=branch.name)
        assert {kind: [schema.get(name=kind, duplicate=False).id] for kind in ids} == ids
        schema_hash = await read_hash_of_schema_in_database(db=db, branch_name=branch.name)
        assert (branch.active_schema_hash.main, schema.get_hash()) == (schema_hash, schema_hash)
        assert await _read_rack_names(db=db, branch=branch, case=case) == [
            RACK_OF_THE_BRANCH,
            RACK_OF_THE_DEFAULT_BRANCH,
        ]
        if case.adds_relationship:
            (device,) = await NodeManager.query(db=db, schema=case.device, branch=branch)
            rack = await device.get_relationship(name="rack").get_peer(db=db, raise_on_error=True)
            assert rack.get_attribute(name="name").value == RACK_OF_THE_BRANCH
        await verify_graph(db=db)

    async def test_rebase_that_fails_leaves_the_branch_its_own_kinds(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        case = DEFAULT_BRANCH_FIRST
        branch = await Branch.get_by_name(db=db, name=case.name)
        before = await read_branch_state(db=db, branch_name=case.name)
        ids_before = await _read_ids(db=db, branch=branch, case=case)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )

        with pytest.raises(RebaseRolledBackError, match=case.name):
            await replace_collaborators(orchestrator, build_step_applier=_build_failing_step_applier).rebase(
                context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID
            )

        assert await read_branch_state(db=db, branch_name=case.name) == before
        branch = await Branch.get_by_name(db=db, name=case.name)
        assert await _read_ids(db=db, branch=branch, case=case) == ids_before
        assert await _read_rack_names(db=db, branch=branch, case=case) == [RACK_OF_THE_BRANCH]
        await verify_graph(db=db)

    @pytest.mark.parametrize("case", CASES)
    async def test_rebase_leaves_the_branch_the_kinds_of_the_default_branch(
        self,
        case: SameKindCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = await Branch.get_by_name(db=db, name=case.name)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )

        await orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)

        await self._assert_branch_has_the_kinds_of_the_default_branch(
            db=db, default_branch=default_branch_scope_class, case=case
        )

    @pytest.mark.parametrize("case", CASES)
    async def test_next_rebase_gives_the_branch_the_labels_changed_on_the_default_branch(
        self,
        case: SameKindCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        await self._load(
            db=db,
            branch=default_branch_scope_class,
            nodes=[
                without_menu_value(
                    kind_definition(f"Rack{case.suffix}", label=CHANGED_LABEL, inherit_from=[case.generic])
                )
            ],
            generics=[without_menu_value(kind_definition(f"Asset{case.suffix}", label=CHANGED_LABEL))],
        )
        branch = await Branch.get_by_name(db=db, name=case.name)
        assert CHANGED_LABEL not in _labels(branch=branch, case=case)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )

        await orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)

        assert _labels(branch=branch, case=case) == [CHANGED_LABEL, CHANGED_LABEL]
        await self._assert_branch_has_the_kinds_of_the_default_branch(
            db=db, default_branch=default_branch_scope_class, case=case
        )

    @pytest.mark.parametrize("case", CASES)
    async def test_merge_after_the_rebases_keeps_one_definition_and_adds_the_nodes_of_the_branch(
        self,
        case: SameKindCase,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        branches: None,
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
        dependency_provider: Provider,
    ) -> None:
        ids_before = await _read_ids(db=db, branch=default_branch_scope_class, case=case)

        await merge_branch(
            db=db,
            branch=await Branch.get_by_name(db=db, name=case.name),
            default_branch=default_branch_scope_class,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

        assert await _read_ids(db=db, branch=default_branch_scope_class, case=case) == ids_before
        assert _labels(branch=default_branch_scope_class, case=case) == [CHANGED_LABEL, CHANGED_LABEL]
        assert await _read_rack_names(db=db, branch=default_branch_scope_class, case=case) == [
            RACK_OF_THE_BRANCH,
            RACK_OF_THE_DEFAULT_BRANCH,
        ]
        await verify_graph(db=db)

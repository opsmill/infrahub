"""The rebase of a branch that has schema changes, with and without schema changes on the default branch."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core.branch import Branch
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.database.validation import verify_graph
from tests.component.core.rebase.helpers import USER_ID, build_context, build_orchestrator
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from tests.adapters.cache import MemoryCache
    from tests.adapters.workflow import WorkflowRecorder
    from tests.component.core.rebase.helpers import CarBranch

CAR_KIND = "TestCar"
GARAGE_KIND = "TestingGarage"
COLOR = {"name": "color", "kind": "Text", "optional": True}
NOTE = {"name": "note", "kind": "Text", "optional": True}


def _car_file(*attributes: dict[str, Any], **properties: Any) -> dict[str, Any]:
    return kind_definition("Car", attributes=attributes, **{**properties, "namespace": "Test"})


async def _read_stored_schema(db: InfrahubDatabase, branch_name: str) -> SchemaBranch:
    return await registry.schema.load_schema_from_db(db=db, branch=await Branch.get_by_name(db=db, name=branch_name))


def _definitions(schema: SchemaBranch) -> dict[str, dict[str, Any]]:
    """Return the definition of every kind of a schema, with the IDs of the kind and of its elements."""
    return {kind: schema.get(name=kind, duplicate=False).model_dump() for kind in schema.all_names}


class TestRebaseOfABranchWithSchemaChanges:
    async def test_branch_keeps_its_stored_schema_and_its_ids_when_the_default_branch_has_no_schema_change(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        car_branch_factory: Callable[[str], Awaitable[CarBranch]],
        memory_cache: MemoryCache,
        workflow_recorder: WorkflowRecorder,
    ) -> None:
        branch = (await car_branch_factory("own-schema-changes")).branch
        garage = kind_definition(
            "Garage",
            attributes=[{"name": "name", "kind": "Text", "unique": True}],
            relationships=[{"name": "cars", "peer": CAR_KIND, "cardinality": "many", "optional": True}],
        )
        for nodes in (
            [garage, _car_file({**COLOR, "label": "Paint"}, NOTE)],
            [_car_file({**COLOR, "label": "Body color"}, {**NOTE, "state": "absent"})],
            [_car_file(NOTE, human_friendly_id=["name__value", "color__value"])],
        ):
            await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(*nodes)))
        before = await _read_stored_schema(db=db, branch_name=branch.name)
        orchestrator = await build_orchestrator(
            db=db, default_branch=default_branch_scope_class, branch=branch, cache=memory_cache
        )

        await orchestrator.rebase(context=build_context(default_branch=default_branch_scope_class), user_id=USER_ID)

        after = await _read_stored_schema(db=db, branch_name=branch.name)
        assert after.get_node(name=CAR_KIND, duplicate=False).get_attribute(name="color").label == "Body color"
        assert _definitions(after) == _definitions(before)
        await verify_graph(db=db)

        with_other_ids = after.duplicate()
        for kind in (CAR_KIND, GARAGE_KIND):
            node = with_other_ids.get_node(name=kind)
            for element in [node, *node.attributes, *node.relationships]:
                element.id = None
            with_other_ids.set(name=kind, schema=node)
        assert _definitions(with_other_ids) != _definitions(after)
        assert SchemaCandidateComparer().differing_kinds(direct_load_schema=after, applied_schema=with_other_ids) == []

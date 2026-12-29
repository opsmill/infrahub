from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.branch import Branch
from infrahub.core.rebase.replaced_kind_deleter import ReplacedKindDeleter
from infrahub.core.timestamp import Timestamp
from tests.unit.core.merge.helpers import build_merge_plan
from tests.unit.core.rebase.helpers import RecordingStoredSchemaStore, change_kind
from tests.unit.core.schema_change.replay.helpers import add_kind, set_kind_property

if TYPE_CHECKING:
    from infrahub.core.merge.schema_plan_builder import MergeSchemaPlan
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.schema_change.operations import SchemaOperation

DEVICE = "TestingDevice"
RACK = "TestingRack"
SITE = "TestingSite"
REBASE_AT = Timestamp("2026-12-07T10:00:00.000000Z")
USER_ID = "4d0c7e2a-6b19-4f3e-8a52-c1d9e7f30b64"
LABEL_DEVICE = set_kind_property(kind=DEVICE, property_name="label", value="Network device")


def _add(name: str) -> SchemaOperation:
    return add_kind(
        kind=f"Testing{name}",
        definition={"name": name, "namespace": "Testing", "attributes": [{"name": "name", "kind": "Text"}]},
    )


def _set_ids(schema: SchemaBranch | None, ids: dict[str, str]) -> SchemaBranch:
    assert schema is not None
    for kind, kind_id in ids.items():
        change_kind(schema=schema, kind=kind, change=lambda node, kind_id=kind_id: setattr(node, "id", kind_id))
    return schema


async def _delete(plan: MergeSchemaPlan, branch_schema: SchemaBranch) -> RecordingStoredSchemaStore:
    schema_store = RecordingStoredSchemaStore(schema=branch_schema)
    await ReplacedKindDeleter(schema_store=schema_store).delete(
        branch=Branch(name="branch-1"), plan=plan, at=REBASE_AT, user_id=USER_ID
    )
    return schema_store


async def test_only_the_kind_that_both_branches_created_is_deleted_from_the_branch(
    equivalence_base_schema: SchemaBranch,
) -> None:
    _set_ids(schema=equivalence_base_schema, ids={DEVICE: "device"})
    plan = build_merge_plan(
        base_schema=equivalence_base_schema,
        default_branch_changes=[[_add("Rack")]],
        branch_changes=[[_add("Rack")], [_add("Site")]],
    )
    branch_schema = _set_ids(
        schema=plan.plan.default_on_branch[0].origin_schema, ids={RACK: "rack-of-branch", SITE: "site-of-branch"}
    )
    _set_ids(schema=plan.plan.final_schema, ids={RACK: "rack-of-default-branch"})

    schema_store = await _delete(plan=plan, branch_schema=branch_schema)

    (save,) = schema_store.saves
    assert save.changes == {RACK: {"-"}}
    assert save.schema.get(name=RACK, duplicate=False).id == "rack-of-branch"
    assert (save.branch.name, save.at, save.user_id) == ("branch-1", REBASE_AT, USER_ID)
    assert branch_schema.has(name=RACK)


async def test_kind_that_the_default_branch_created_again_is_not_deleted_from_a_branch_that_did_not_create_it(
    equivalence_base_schema: SchemaBranch,
) -> None:
    _set_ids(schema=equivalence_base_schema, ids={DEVICE: "device"})
    plan = build_merge_plan(base_schema=equivalence_base_schema, default_branch_changes=[[LABEL_DEVICE]])
    branch_schema = _set_ids(schema=plan.plan.default_on_branch[0].origin_schema, ids={DEVICE: "device"})
    _set_ids(schema=plan.plan.final_schema, ids={DEVICE: "device-created-again"})

    schema_store = await _delete(plan=plan, branch_schema=branch_schema)

    assert schema_store.saves == []

"""The merge of a branch that gives a node a unique value when the default branch renamed the kind of that node."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from infrahub.exceptions import MergeConstraintsViolatedError
from tests.helpers.schema_load import SCHEMA_FILE_VERSION, load_schema_on_branch, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "device-r1"
USER_ID = "merge-user"
DEVICE = "InfraDevice"
HOST = "InfraHost"
DUPLICATE_NAME = "r1"


def _device_file(*, name: str, ids: dict[str, str] | None = None) -> dict[str, Any]:
    """Return a schema file with one kind named `name` in the namespace `Infra`, whose attribute `name` is unique.

    Args:
        ids: The IDs of the kind and of its attribute `name`, which make the file rename the kind that holds them.

    """
    ids = ids or {}
    node: dict[str, Any] = {
        "name": name,
        "namespace": "Infra",
        "include_in_menu": False,
        "attributes": [{"name": "name", "kind": "Text", "unique": True}],
    }
    if ids:
        node["id"] = ids["node"]
        node["attributes"][0]["id"] = ids["name"]
    return {"version": SCHEMA_FILE_VERSION, "nodes": [node]}


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
async def test_merge_is_refused_when_the_branch_gives_a_device_the_name_of_a_host(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**_device_file(name="Device")))
    device = await create_and_save(db=db, branch=default_branch, schema=DEVICE, name="d1")
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)

    device_schema = registry.schema.get_schema_branch(name=default_branch.name).get(name=DEVICE, duplicate=False)
    ids = {"node": device_schema.get_id(), "name": device_schema.get_attribute("name").get_id()}
    await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**_device_file(name="Host", ids=ids)))
    host = await create_and_save(db=db, branch=default_branch, schema=HOST, name=DUPLICATE_NAME)
    device_on_branch = await NodeManager.get_one(db=db, branch=branch, id=device.id, raise_on_error=True)
    device_on_branch.name.value = DUPLICATE_NAME
    await device_on_branch.save(db=db)

    with pytest.raises(MergeConstraintsViolatedError) as refusal:
        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

    labels = [f"InfraDevice(ID: {device.id})", f"InfraHost: {host.id}"]
    assert sorted(violation.message for violation in refusal.value.violations) == sorted(
        [
            *(
                f"Node-level 'uniqueness_constraints' constraint violation on schema 'InfraHost'. Node ({label}) is "
                f"not compliant. The error relates to field name.value='{DUPLICATE_NAME}'."
                for label in labels
            ),
            *(
                f"Attribute-level 'unique' constraint violation on schema 'InfraHost'. Node ({label}) is not "
                f"compliant. The error relates to field name='{DUPLICATE_NAME}'."
                for label in labels
            ),
        ]
    )
    hosts = await NodeManager.query(db=db, branch=default_branch, schema=HOST, filters={"name__value": DUPLICATE_NAME})
    assert [node.id for node in hosts] == [host.id]

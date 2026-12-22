"""The merge of a branch that gives a node a unique value when the default branch renamed the attribute of that value."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema import SchemaRoot
from infrahub.exceptions import MergeFailedError
from tests.helpers.schema_load import (
    kind_definition,
    load_schema_on_branch,
    renamed_attribute,
    schema_file,
    store_default_branch_schema,
)
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "device-r1"
USER_ID = "merge-user"
DEVICE = "TestingDevice"
DUPLICATE_NAME = "r1"
NAME_ATTRIBUTE = {"name": "name", "kind": "Text", "unique": True}


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
async def test_merge_is_rolled_back_when_the_branch_gives_a_device_the_hostname_of_another_device(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    await store_default_branch_schema(db=db, default_branch=default_branch)
    await load_schema_on_branch(
        db=db,
        branch=default_branch,
        schema=SchemaRoot(**schema_file(kind_definition("Device", attributes=[NAME_ATTRIBUTE]))),
    )
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)

    hostname = renamed_attribute(branch=default_branch, kind=DEVICE, attribute=NAME_ATTRIBUTE, new_name="hostname")
    await load_schema_on_branch(
        db=db, branch=default_branch, schema=SchemaRoot(**schema_file(kind_definition("Device", attributes=[hostname])))
    )
    device_on_default = await create_and_save(db=db, branch=default_branch, schema=DEVICE, hostname=DUPLICATE_NAME)
    device_on_branch = await create_and_save(db=db, branch=branch, schema=DEVICE, name=DUPLICATE_NAME)

    with pytest.raises(
        MergeFailedError,
        match=(
            r"^Failed to merge branch 'device-r1': the final check failed\. The validation "
            r"node\.uniqueness_constraints\.update of the kind 'TestingDevice' failed for 2 objects\. The merge was "
            r"rolled back and the default branch is unchanged\. Fix the cause and merge again\.$"
        ),
    ):
        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

    devices = await NodeManager.query(db=db, branch=default_branch, schema=DEVICE)
    assert [(node.id, node.get_attribute("hostname").value) for node in devices] == [
        (device_on_default.id, DUPLICATE_NAME)
    ]
    assert (await Branch.get_by_name(db=db, name=BRANCH_NAME)).status is BranchStatus.OPEN
    branch_devices = await NodeManager.query(
        db=db, branch=branch, schema=DEVICE, filters={"name__value": DUPLICATE_NAME}
    )
    assert [node.id for node in branch_devices] == [device_on_branch.id]

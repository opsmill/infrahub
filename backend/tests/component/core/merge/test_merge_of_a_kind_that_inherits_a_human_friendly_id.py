"""The merge of a kind added on the branch that inherits a human-friendly ID that the default branch gave its generic."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.schema import SchemaRoot
from infrahub.exceptions import MergeConstraintsViolatedError
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.branch import Branch
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "shelf"
USER_ID = "merge-user"
SHELF = "TestingShelf"
DUPLICATE_NAME = "s1"
NAME_ATTRIBUTE = {"name": "name", "kind": "Text"}


@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
async def test_merge_is_refused_when_the_inherited_human_friendly_id_is_not_unique_on_the_nodes_of_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
) -> None:
    await store_default_branch_schema(db=db, default_branch=default_branch)
    interface = kind_definition("Interface", attributes=[NAME_ATTRIBUTE])
    await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**schema_file(generics=[interface])))
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)

    interface_with_hfid = {**interface, "human_friendly_id": ["name__value"]}
    await load_schema_on_branch(
        db=db, branch=default_branch, schema=SchemaRoot(**schema_file(generics=[interface_with_hfid]))
    )
    shelf = kind_definition("Shelf", inherit_from=["TestingInterface"])
    await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(shelf, generics=[interface])))
    shelves = [await create_and_save(db=db, branch=branch, schema=SHELF, name=DUPLICATE_NAME) for _ in range(2)]

    with pytest.raises(MergeConstraintsViolatedError) as refusal:
        await merge_with_the_components_of_a_merge(
            compare_before_merge=True,
            db=db,
            branch=branch,
            default_branch=default_branch,
            dependency_provider=dependency_provider,
            user_id=USER_ID,
        )

    labels = [f"{SHELF}(ID: {shelf_node.id})" for shelf_node in shelves]
    assert sorted(violation.message for violation in refusal.value.violations) == sorted(
        [
            *(
                "Node-level 'uniqueness_constraints' constraint violation on schema 'TestingInterface'. "
                f"Node ({label}) is not compliant. The error relates to field name.value='{DUPLICATE_NAME}'."
                for label in labels
            ),
            *(
                f"Attribute-level 'unique' constraint violation on schema '{SHELF}'. Node ({label}) is not "
                f"compliant. The error relates to field name='{DUPLICATE_NAME}'."
                for label in labels
            ),
        ]
    )
    assert await NodeManager.query(db=db, branch=default_branch, schema="TestingInterface") == []

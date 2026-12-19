"""The merge of relationships whose kind has another name on the default branch than when they were added."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.core.schema import SchemaRoot
from tests.helpers.schema_load import kind_definition, load_schema_on_branch, schema_file, store_default_branch_schema
from tests.node_creation import create_and_save

from .helpers import merge_with_the_components_of_a_merge

if TYPE_CHECKING:
    from fast_depends import Provider

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

BRANCH_NAME = "rack"
USER_ID = "merge-user"
TAG = kind_definition("Tag", attributes=[{"name": "name", "kind": "Text"}])
RACK = kind_definition("Rack", attributes=[{"name": "name", "kind": "Text"}])
TAGS = {"name": "tags", "peer": "TestingTag", "cardinality": "many", "optional": True}
RACK_AND_TAG_IDENTIFIER = "testingrack__testingtag"


def _renamed_rack(branch: Branch, rack: dict[str, Any]) -> dict[str, Any]:
    """Return the rack kind of a branch under the name `Cabinet`, identified by the IDs that the branch gives it."""
    schema = registry.schema.get_schema_branch(name=branch.name).get(name="TestingRack", duplicate=False)
    return {
        **rack,
        "name": "Cabinet",
        "id": schema.get_id(),
        "attributes": [
            {**attribute, "id": schema.get_attribute(attribute["name"]).get_id()} for attribute in rack["attributes"]
        ],
        "relationships": [
            {**relationship, "id": schema.get_relationship(relationship["name"]).get_id()}
            for relationship in rack["relationships"]
        ],
    }


@dataclass(frozen=True)
class RenamedKindCase:
    name: str
    """How each branch changed the schema."""


CASES = [
    RenamedKindCase(name="kind_added_on_both_branches_then_renamed_on_the_branch"),
    RenamedKindCase(name="relationship_added_on_the_branch_to_a_kind_that_the_default_branch_renamed"),
]


async def _change_both_branches(*, db: InfrahubDatabase, default_branch: Branch, case_name: str) -> Branch:
    """Change the schema of both branches as the case says, and return the branch."""
    if case_name == "kind_added_on_both_branches_then_renamed_on_the_branch":
        await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**schema_file(TAG)))
        branch = await create_branch(branch_name=BRANCH_NAME, db=db)
        rack_with_tags = {**RACK, "relationships": [TAGS]}
        await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**schema_file(TAG, rack_with_tags)))
        await load_schema_on_branch(db=db, branch=branch, schema=SchemaRoot(**schema_file(TAG, rack_with_tags)))
        await load_schema_on_branch(
            db=db, branch=branch, schema=SchemaRoot(**schema_file(TAG, _renamed_rack(branch, rack_with_tags)))
        )
        return branch

    await load_schema_on_branch(db=db, branch=default_branch, schema=SchemaRoot(**schema_file(TAG, RACK)))
    branch = await create_branch(branch_name=BRANCH_NAME, db=db)
    await load_schema_on_branch(
        db=db, branch=default_branch, schema=SchemaRoot(**schema_file(TAG, _renamed_rack(default_branch, RACK)))
    )
    await load_schema_on_branch(
        db=db, branch=branch, schema=SchemaRoot(**schema_file(TAG, {**RACK, "relationships": [TAGS]}))
    )
    return branch


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.name)
@pytest.mark.usefixtures("pinned_merge_failure_grace_period")
async def test_merged_relationship_keeps_the_identifier_of_the_edges_of_the_branch(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    dependency_provider: Provider,
    case: RenamedKindCase,
) -> None:
    await store_default_branch_schema(db=db, default_branch=default_branch)
    branch = await _change_both_branches(db=db, default_branch=default_branch, case_name=case.name)
    branch_schema = registry.schema.get_schema_branch(name=branch.name)
    rack_kind = "TestingCabinet" if branch_schema.has(name="TestingCabinet") else "TestingRack"
    tag = await create_and_save(db=db, branch=branch, schema="TestingTag", name="t1")
    rack = await create_and_save(db=db, branch=branch, schema=rack_kind, name="r1", tags=[tag])

    await merge_with_the_components_of_a_merge(
        compare_before_merge=True,
        db=db,
        branch=branch,
        default_branch=default_branch,
        dependency_provider=dependency_provider,
        user_id=USER_ID,
    )

    assert (await Branch.get_by_name(db=db, name=branch.name)).status is BranchStatus.MERGED
    cabinet = registry.schema.get_schema_branch(name=default_branch.name).get(name="TestingCabinet", duplicate=False)
    relationship = cabinet.get_relationship("tags")
    assert (relationship.peer, relationship.identifier) == ("TestingTag", RACK_AND_TAG_IDENTIFIER)
    rack_on_default_branch = await NodeManager.get_one(db=db, branch=default_branch, id=rack.id, raise_on_error=True)
    assert rack_on_default_branch.get_kind() == "TestingCabinet"
    assert list(await rack_on_default_branch.get_relationship("tags").get_peers(db=db)) == [tag.id]

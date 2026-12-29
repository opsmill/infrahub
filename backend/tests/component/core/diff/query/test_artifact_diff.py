"""The artifacts that a branch changed, compared with the default branch."""

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.diff.query.artifact import ArtifactDiffQuery
from infrahub.core.initialization import create_branch
from infrahub.core.timestamp import Timestamp
from tests.helpers.planner_statistics import refresh_planner_statistics

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

ARTIFACT_COUNT = 150
"""Neo4j reads the artifacts in batches of 128, and these fill more than one."""

CREATE_ARTIFACTS = """
MATCH (root:Root)
MATCH (definition:Node {uuid: "definition"})
UNWIND $indexes AS index
CREATE (target:Node {uuid: "target-" + index})
CREATE (artifact:Node:CoreArtifact {uuid: "artifact-" + index})-[:IS_PART_OF $edge]->(root)
CREATE (artifact)-[:IS_RELATED $edge]->(:Relationship {name: "artifact__node"})<-[:IS_RELATED $edge]-(target)
CREATE (artifact)-[:IS_RELATED $edge]->(:Relationship {name: "artifact__artifact_definition"})
    <-[:IS_RELATED $edge]-(definition)
WITH artifact, index
UNWIND ["checksum", "storage_id"] AS name
CREATE (artifact)-[:HAS_ATTRIBUTE $edge]->(:Attribute {name: name})
    -[:HAS_VALUE $edge]->(:AttributeValue {value: name + "-" + index})
"""

CHANGE_ARTIFACTS = """
UNWIND $indexes AS index
MATCH (:CoreArtifact {uuid: "artifact-" + index})-[:HAS_ATTRIBUTE]->(attribute:Attribute)
CREATE (attribute)-[:HAS_VALUE $edge]->(:AttributeValue {value: "new-" + attribute.name + "-" + index})
"""


async def test_every_artifact_has_its_values_on_both_branches(db: InfrahubDatabase, default_branch: Branch) -> None:
    await db.execute_query(query='CREATE (:Node:CoreArtifactDefinition {uuid: "definition"})')
    main_edge = {
        "branch": default_branch.name,
        "branch_level": default_branch.hierarchy_level,
        "status": "active",
        "from": Timestamp().to_string(),
    }
    new_index, *changed_indexes = range(ARTIFACT_COUNT)
    branch = await create_branch(db=db, branch_name="regenerated-artifacts")
    branch_edge = main_edge | {
        "branch": branch.name,
        "branch_level": branch.hierarchy_level,
        "from": Timestamp().to_string(),
    }
    await db.execute_query(query=CREATE_ARTIFACTS, params={"indexes": [new_index], "edge": branch_edge})
    await db.execute_query(query=CREATE_ARTIFACTS, params={"indexes": changed_indexes, "edge": main_edge})
    await db.execute_query(query=CHANGE_ARTIFACTS, params={"indexes": changed_indexes, "edge": branch_edge})
    await refresh_planner_statistics(db=db)

    query = await ArtifactDiffQuery.init(
        db=db,
        branch=branch,
        target_branch=default_branch,
        target_rel_identifier="artifact__node",
        definition_rel_identifier="artifact__artifact_definition",
    )
    await query.execute(db=db)

    values = {
        result.get_node("source_artifact").get("uuid"): (
            result.get_as_str("source_checksum"),
            result.get_as_str("source_storage_id"),
            result.get_as_str("target_checksum"),
            result.get_as_str("target_storage_id"),
        )
        for result in query.get_results()
    }
    assert values == {
        f"artifact-{new_index}": (f"checksum-{new_index}", f"storage_id-{new_index}", None, None),
        **{
            f"artifact-{index}": (
                f"new-checksum-{index}",
                f"new-storage_id-{index}",
                f"checksum-{index}",
                f"storage_id-{index}",
            )
            for index in changed_indexes
        },
    }

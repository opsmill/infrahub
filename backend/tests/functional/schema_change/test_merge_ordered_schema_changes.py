from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch.enums import BranchStatus
from infrahub.core.manager import NodeManager
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.registry import registry
from infrahub.core.schema.constants import INTERNAL_SCHEMA_NODE_KINDS
from infrahub.database.validation import verify_graph
from infrahub.workers.dependencies import build_database
from tests.helpers.db_query_failer import DatabaseErrorQueryInfrahubDatabase
from tests.helpers.dependency_override import override_dependency
from tests.helpers.schema_load import store_default_branch_schema
from tests.integration.schema_lifecycle.shared import (
    CAR_KIND,
    MANUFACTURER_KIND_01,
    PERSON_KIND,
    TAG_KIND,
    TestSchemaLifecycleBase,
)

from .shared import (
    MergeApplication,
    MergeMigration,
    MergeStep,
    MergeValidation,
    attribute_names,
    attribute_values,
    create_node,
    kind_with,
    load_kinds,
    merge_refusal,
    read_merge_application,
    relationship_names,
    stored_attribute_names,
    stored_branch_status,
    stored_relationship_identifiers,
    with_attribute,
    with_attribute_property,
    with_relationship,
    with_renamed_attribute,
    with_renamed_relationship,
    without_attribute,
    without_relationship,
)

if TYPE_CHECKING:
    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

INTERIOR_KIND = "TestingInterior"
GLOBAL_BRANCH = "-global-"
ATTRIBUTE_RENAME_MIGRATION_QUERY = "migration_attribute_name_update_01"
DATABASE_MESSAGE = "Neo.DatabaseError.Statement.ExecutionFailed: could not rename the attribute"

OPERATION_MIGRATIONS_QUERY = """
query {
  InfrahubSchemaChange {
    edges {
      node {
        name
        operations {
          edges { node { operation_type element_name migrations { edges { node { id } } } } }
        }
        steps {
          edges { node { application { type } migrations { edges { node { id } } } } }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class DefaultBranchDataset:
    """The nodes that the default branch holds before any scenario: two persons, one manufacturer, two cars, one tag and one interior."""

    person_ids: dict[str, str]
    manufacturer_id: str
    car_ids: dict[str, str]
    tag_id: str
    interior_id: str


@dataclass(frozen=True)
class BranchWithThreeSchemaChanges:
    branch_name: str
    car_of_the_default_branch_id: str
    """The car that the default branch created after the branch was created."""


async def _branches_with_attribute(db: InfrahubDatabase, node_id: str, name: str) -> list[str]:
    """Return the branches on which the database holds an active attribute of this name for the node."""
    results = await db.execute_query(
        query="""
        MATCH (:Node {uuid: $node_id})-[edge:HAS_ATTRIBUTE]->(:Attribute {name: $name})
        WHERE edge.status = "active" AND edge.to IS NULL
        RETURN edge.branch AS branch
        """,
        params={"node_id": node_id, "name": name},
        name="test_branches_with_attribute",
    )
    return sorted(str(result.get("branch")) for result in results)


async def _migrations_of_operation(
    client: InfrahubClient, *, branch_name: str, schema_change: str, element_name: str
) -> dict[str, list[str]]:
    """Return the migrations that the one operation on an element of a schema change lists, and those of each step of the schema change.

    The result holds the IDs of the migrations under `operation`, and under the type of the application of each step.
    """
    result = await client.execute_graphql(query=OPERATION_MIGRATIONS_QUERY, branch_name=branch_name)
    [node] = [edge["node"] for edge in result["InfrahubSchemaChange"]["edges"] if edge["node"]["name"] == schema_change]
    [operation] = [edge["node"] for edge in node["operations"]["edges"] if edge["node"]["element_name"] == element_name]
    migrations = {"operation": [edge["node"]["id"] for edge in operation["migrations"]["edges"]]}
    for step in node["steps"]["edges"]:
        migrations.setdefault(step["node"]["application"]["type"], []).extend(
            migration["node"]["id"] for migration in step["node"]["migrations"]["edges"]
        )
    return migrations


class TestMergeOfOrderedSchemaChanges(TestSchemaLifecycleBase):
    """Merges of branches that hold schema changes, through the `BranchMerge` mutation.

    Each scenario creates a branch of its own from the default branch as the scenarios before it left it, and the
    scenarios run in the order written: the version of a schema change counts the schema changes stored before it.
    """

    @pytest.fixture(scope="class")
    async def default_branch_dataset(
        self,
        db: InfrahubDatabase,
        initialize_registry: None,
        client: InfrahubClient,
        schema_person_base: dict[str, Any],
        schema_car_base: dict[str, Any],
        schema_manufacturer_base: dict[str, Any],
        schema_tag_base: dict[str, Any],
        schema_interior_base: dict[str, Any],
    ) -> DefaultBranchDataset:
        await store_default_branch_schema(db=db)
        await load_kinds(
            client,
            schema_person_base,
            schema_car_base,
            schema_manufacturer_base,
            schema_tag_base,
            schema_interior_base,
            branch_name=registry.default_branch,
        )

        person_ids = {
            name: await create_node(client, PERSON_KIND, name=name, height=height)
            for name, height in (("john", 180), ("jane", 170))
        }
        manufacturer_id = await create_node(client, MANUFACTURER_KIND_01, name="renault", description="French")
        car_ids = {
            name: await create_node(
                client, CAR_KIND, name=name, color=color, owner=person_ids[owner], manufacturer=manufacturer_id
            )
            for name, color, owner in (("megane", "red", "john"), ("clio", "blue", "jane"))
        }
        return DefaultBranchDataset(
            person_ids=person_ids,
            manufacturer_id=manufacturer_id,
            car_ids=car_ids,
            tag_id=await create_node(client, TAG_KIND, name="electric"),
            interior_id=await create_node(client, INTERIOR_KIND, material="vinyl"),
        )

    @pytest.fixture(scope="class")
    async def branch_with_three_schema_changes(
        self,
        client: InfrahubClient,
        default_branch_dataset: DefaultBranchDataset,
        schema_car_base: dict[str, Any],
        schema_person_base: dict[str, Any],
    ) -> BranchWithThreeSchemaChanges:
        """A branch that adds, renames and removes an attribute in three schema loads, and a default branch that changed after it.

        The attribute that the branch adds is branch agnostic. The branch creates one car and changes another. The
        default branch then adds an attribute of its own to the car, and creates one car and one person.
        """
        branch = await client.branch.create(branch_name="three-schema-changes")
        car = with_attribute(
            schema_car_base, name="nbr_seats", kind="Number", optional=True, default_value=5, branch="agnostic"
        )
        await load_kinds(client, car, branch_name=branch.name)
        car = with_renamed_attribute(car, branch_name=branch.name, name="color", new_name="paint")
        await load_kinds(client, car, branch_name=branch.name)
        await load_kinds(client, without_attribute(schema_person_base, "height"), branch_name=branch.name)

        await create_node(
            client,
            CAR_KIND,
            branch_name=branch.name,
            name="zoe",
            paint="white",
            owner=default_branch_dataset.person_ids["john"],
            manufacturer=default_branch_dataset.manufacturer_id,
        )
        megane = await client.get(kind=CAR_KIND, id=default_branch_dataset.car_ids["megane"], branch=branch.name)
        megane.description.value = "Family car"
        await megane.save()

        await load_kinds(
            client,
            with_attribute(schema_car_base, name="mileage", kind="Number", optional=True, default_value=0),
            branch_name=registry.default_branch,
        )
        twingo_id = await create_node(
            client,
            CAR_KIND,
            name="twingo",
            color="green",
            owner=default_branch_dataset.person_ids["jane"],
            manufacturer=default_branch_dataset.manufacturer_id,
        )
        await create_node(client, PERSON_KIND, name="jack", height=165)
        return BranchWithThreeSchemaChanges(branch_name=branch.name, car_of_the_default_branch_id=twingo_id)

    async def test_migration_that_fails_in_the_second_schema_change_of_the_branch_leaves_the_default_branch_as_it_was(
        self,
        db: InfrahubDatabase,
        db_class: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        dependency_provider: Provider,
        default_branch_dataset: DefaultBranchDataset,
        branch_with_three_schema_changes: BranchWithThreeSchemaChanges,
    ) -> None:
        branch_name = branch_with_three_schema_changes.branch_name
        megane_id = default_branch_dataset.car_ids["megane"]
        twingo_id = branch_with_three_schema_changes.car_of_the_default_branch_id
        cars_before = await attribute_values(db, CAR_KIND)
        persons_before = await attribute_values(db, PERSON_KIND)
        # The load on the branch wrote the branch-agnostic attribute of the cars that the branch reads.
        assert await _branches_with_attribute(db, megane_id, "nbr_seats") == [GLOBAL_BRANCH]
        assert await _branches_with_attribute(db, twingo_id, "nbr_seats") == []
        failing_database = DatabaseErrorQueryInfrahubDatabase.with_message(
            db=db_class, failing_query_names={ATTRIBUTE_RENAME_MIGRATION_QUERY}, error_message=DATABASE_MESSAGE
        )

        with override_dependency(
            build_database,
            lambda singleton=True: failing_database,  # noqa: ARG005
            dependency_provider=dependency_provider,
        ):
            messages = await merge_refusal(client, branch_name)

        error = (
            "Failed to merge branch 'three-schema-changes': the schema change 'testingcar_color_update' (version 3) "
            "failed in the migration attribute.name.update on schema/TestingCar/paint/name. The merge was rolled back "
            "and the default branch is unchanged. Fix the cause and merge again."
        )
        assert messages == [error]
        assert await read_merge_application(client=client, db=db, source_branch=branch_name) == MergeApplication(
            status="ROLLED_BACK",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="ROLLED_BACK",
                    schema_change="main:00002_testingcar_mileage_add",
                    operations=["ELEMENT_ADD TestingCar.mileage"],
                    migrations=[
                        MergeMigration(
                            name="node.attribute.add",
                            path="schema/TestingCar/mileage",
                            nbr_nodes=1,
                            status="ROLLED_BACK",
                        )
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="ROLLED_BACK",
                    schema_change="three-schema-changes:00002_testingcar_nbr_seats_add",
                    operations=["ELEMENT_ADD TestingCar.nbr_seats"],
                    migrations=[
                        MergeMigration(
                            name="node.attribute.add",
                            path="schema/TestingCar/nbr_seats",
                            nbr_nodes=1,
                            status="ROLLED_BACK",
                        )
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="FAILED",
                    schema_change="three-schema-changes:00003_testingcar_color_update",
                    operations=["ELEMENT_PROPERTY TestingCar.color.name"],
                    migrations=[
                        MergeMigration(
                            name="attribute.name.update",
                            path="schema/TestingCar/paint/name",
                            nbr_nodes=0,
                            status="FAILED",
                        )
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="three-schema-changes:00004_testingperson_height_remove",
                    operations=["ELEMENT_REMOVE TestingPerson.height"],
                ),
            ],
            error=error,
        )
        assert attribute_names(CAR_KIND) == ["color", "description", "mileage", "name"]
        assert await stored_attribute_names(db, CAR_KIND) == ["color", "description", "mileage", "name"]
        assert attribute_names(PERSON_KIND) == ["description", "height", "name"]
        assert await stored_attribute_names(db, PERSON_KIND) == ["description", "height", "name"]
        assert await attribute_values(db, CAR_KIND) == cars_before
        assert await attribute_values(db, PERSON_KIND) == persons_before
        assert await _branches_with_attribute(db, megane_id, "nbr_seats") == [GLOBAL_BRANCH]
        assert await _branches_with_attribute(db, twingo_id, "nbr_seats") == []
        assert await stored_branch_status(db, branch_name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[CAR_KIND, PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_merge_after_a_failed_merge_applies_each_schema_change_of_both_branches_as_one_step(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        branch_with_three_schema_changes: BranchWithThreeSchemaChanges,
    ) -> None:
        branch_name = branch_with_three_schema_changes.branch_name

        await client.branch.merge(branch_name=branch_name)

        assert await read_merge_application(client=client, db=db, source_branch=branch_name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00002_testingcar_mileage_add",
                    operations=["ELEMENT_ADD TestingCar.mileage"],
                    # The car that the branch created; the two cars that the branch changed already hold the attribute.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingCar/mileage", nbr_nodes=1)
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00003_testingcar_nbr_seats_add",
                    operations=["ELEMENT_ADD TestingCar.nbr_seats"],
                    # The car that the default branch created after the branch was created.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingCar/nbr_seats", nbr_nodes=1)
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00004_testingcar_color_update",
                    operations=["ELEMENT_PROPERTY TestingCar.color.name"],
                    migrations=[
                        MergeMigration(name="attribute.name.update", path="schema/TestingCar/paint/name", nbr_nodes=1)
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00005_testingperson_height_remove",
                    operations=["ELEMENT_REMOVE TestingPerson.height"],
                    # The person that the default branch created after the branch was created.
                    migrations=[
                        MergeMigration(name="node.attribute.remove", path="schema/TestingPerson/height", nbr_nodes=1)
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="attribute.name.update", path="schema/TestingCar/paint/name"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingCar/mileage"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingCar/nbr_seats"),
                MergeValidation(constraint_name="node.attribute.remove", path="schema/TestingPerson/height"),
            ],
        )
        assert attribute_names(CAR_KIND) == ["description", "mileage", "name", "nbr_seats", "paint"]
        assert await stored_attribute_names(db, CAR_KIND) == ["description", "mileage", "name", "nbr_seats", "paint"]
        assert attribute_names(PERSON_KIND) == ["description", "name"]
        assert await stored_attribute_names(db, PERSON_KIND) == ["description", "name"]
        assert await attribute_values(db, CAR_KIND) == {
            "megane": {"description": "Family car", "paint": "red", "mileage": 0, "nbr_seats": 5},
            "clio": {"description": None, "paint": "blue", "mileage": 0, "nbr_seats": 5},
            "zoe": {"description": None, "paint": "white", "mileage": 0, "nbr_seats": 5},
            "twingo": {"description": None, "paint": "green", "mileage": 0, "nbr_seats": 5},
        }
        assert await attribute_values(db, PERSON_KIND) == {
            "john": {"description": None},
            "jane": {"description": None},
            "jack": {"description": None},
        }
        assert await _branches_with_attribute(
            db, branch_with_three_schema_changes.car_of_the_default_branch_id, "nbr_seats"
        ) == [GLOBAL_BRANCH]
        assert await stored_branch_status(db, branch_name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[CAR_KIND, PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_removal_that_the_default_branch_already_made_is_left_out_and_the_addition_loaded_with_it_is_applied(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch_dataset: DefaultBranchDataset,
        schema_manufacturer_base: dict[str, Any],
    ) -> None:
        without_description = without_attribute(schema_manufacturer_base, "description")
        branch = await client.branch.create(branch_name="removal-on-both")
        await load_kinds(
            client,
            with_attribute(without_description, name="country", kind="Text", optional=True, default_value="unknown"),
            branch_name=branch.name,
        )
        await load_kinds(client, without_description, branch_name=registry.default_branch)
        await create_node(client, MANUFACTURER_KIND_01, name="peugeot")

        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="SKIPPED",
                    schema_change="main:00006_testingmanufacturer_description_remove",
                    left_out=[("ELEMENT_REMOVE TestingManufacturer.description", "ALREADY_REMOVED_ON_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00007_testingmanufacturer_country_add",
                    operations=["ELEMENT_ADD TestingManufacturer.country"],
                    left_out=[("ELEMENT_REMOVE TestingManufacturer.description", "ALREADY_REMOVED_ON_DEFAULT_BRANCH")],
                    # The manufacturer that the default branch created after the branch was created.
                    migrations=[
                        MergeMigration(
                            name="node.attribute.add", path="schema/TestingManufacturer/country", nbr_nodes=1
                        )
                    ],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingManufacturer/country"),
                MergeValidation(constraint_name="node.attribute.remove", path="schema/TestingManufacturer/description"),
            ],
        )
        assert attribute_names(MANUFACTURER_KIND_01) == ["country", "name"]
        assert await stored_attribute_names(db, MANUFACTURER_KIND_01) == ["country", "name"]
        assert await attribute_values(db, MANUFACTURER_KIND_01) == {
            "renault": {"country": "unknown"},
            "peugeot": {"country": "unknown"},
        }
        on_default_branch = await _migrations_of_operation(
            client,
            branch_name=registry.default_branch,
            schema_change="00007_testingmanufacturer_country_add",
            element_name="country",
        )
        on_branch = await _migrations_of_operation(
            client,
            branch_name=branch.name,
            schema_change="00006_testingmanufacturer_description_remove_and_1_more",
            element_name="country",
        )
        assert sorted(on_default_branch) == ["MERGE", "operation"]
        assert len(on_default_branch["MERGE"]) == 1
        assert on_default_branch["operation"] == on_default_branch["MERGE"]
        assert sorted(on_branch) == ["LOAD", "operation"]
        assert len(on_branch["operation"]) == 1
        assert set(on_branch["operation"]) < set(on_branch["LOAD"])
        assert set(on_branch["LOAD"]).isdisjoint(on_default_branch["MERGE"])
        await verify_graph(db=db, kinds=[MANUFACTURER_KIND_01, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attribute_that_both_branches_renamed_stays_refused_once_the_branch_gives_it_the_name_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
        schema_tag_base: dict[str, Any],
    ) -> None:
        branch = await client.branch.create(branch_name="rename-on-both")
        with_title = with_renamed_attribute(schema_tag_base, branch_name=branch.name, name="name", new_name="title")
        await load_kinds(client, with_title, branch_name=branch.name)
        await create_node(client, TAG_KIND, branch_name=branch.name, title="hybrid")
        await load_kinds(
            client,
            with_renamed_attribute(schema_tag_base, branch_name=registry.default_branch, name="name", new_name="label"),
            branch_name=registry.default_branch,
        )
        await create_node(client, TAG_KIND, label="diesel")

        messages = await merge_refusal(client, branch.name)

        # Each direction refuses its own schema change, and the two have the same summary and the same version.
        refusal = (
            "Schema change 'testingtag_name_update' (version 8): Both branches renamed the attribute 'name' of "
            "'TestingTag': the branch to 'title', the default branch to 'label'. Make the branch's changes again on a "
            "new branch without the rename.\n"
            "Schema change 'testingtag_name_update' (version 8): Both branches renamed the attribute 'name' of "
            "'TestingTag': the branch to 'title', the default branch to 'label'. Make the branch's changes again on a "
            "new branch without the rename."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00008_testingtag_name_update",
                    operations=["ELEMENT_PROPERTY TestingTag.name.name"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="rename-on-both:00008_testingtag_name_update",
                    operations=["ELEMENT_PROPERTY TestingTag.name.name"],
                ),
            ],
            error=refusal,
        )
        assert await attribute_values(db, TAG_KIND, key="label") == {"electric": {}, "diesel": {}}
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None

        await load_kinds(
            client,
            with_renamed_attribute(with_title, branch_name=branch.name, name="title", new_name="label"),
            branch_name=branch.name,
        )
        messages = await merge_refusal(client, branch.name)

        refusal = (
            "Schema change 'testingtag_name_update' (version 8): Both branches renamed the attribute 'name' of "
            "'TestingTag' to 'label'. Make the branch's changes again on a new branch without the rename.\n"
            "Schema change 'testingtag_name_update' (version 8): Both branches renamed the attribute 'name' of "
            "'TestingTag' to 'label'. Make the branch's changes again on a new branch without the rename."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00008_testingtag_name_update",
                    operations=["ELEMENT_PROPERTY TestingTag.name.name"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="rename-on-both:00008_testingtag_name_update",
                    operations=["ELEMENT_PROPERTY TestingTag.name.name"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="rename-on-both:00009_testingtag_title_update",
                    operations=["ELEMENT_PROPERTY TestingTag.title.name"],
                ),
            ],
            error=refusal,
        )
        # Each branch gave the tag from before the branch an attribute of its own under the new name.
        assert await _branches_with_attribute(db, default_branch_dataset.tag_id, "label") == ["main", "rename-on-both"]
        assert attribute_names(TAG_KIND) == ["label"]
        assert await stored_attribute_names(db, TAG_KIND) == ["label"]
        assert await attribute_values(db, TAG_KIND, key="label") == {"electric": {}, "diesel": {}}
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[TAG_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_removal_of_an_attribute_that_the_default_branch_changed_merges_once_the_default_branch_removes_it(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
        schema_person_base: dict[str, Any],
    ) -> None:
        person = without_attribute(schema_person_base, "height")
        without_description = without_attribute(person, "description")
        persons_before = await attribute_values(db, PERSON_KIND)
        branch = await client.branch.create(branch_name="removal-of-a-changed-attribute")
        await load_kinds(client, without_description, branch_name=branch.name)
        await load_kinds(
            client,
            with_attribute_property(person, "description", label="Biography"),
            branch_name=registry.default_branch,
        )

        messages = await merge_refusal(client, branch.name)

        refusal = (
            "Schema change 'testingperson_description_update' (version 9): The branch removed the attribute "
            "'description' of 'TestingPerson', which the default branch changed. Remove it on the default branch as "
            "well, or make the branch's changes again on a new branch without the removal."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00009_testingperson_description_update",
                    operations=["ELEMENT_PROPERTY TestingPerson.description.label"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="removal-of-a-changed-attribute:00009_testingperson_description_remove",
                    operations=["ELEMENT_REMOVE TestingPerson.description"],
                ),
            ],
            error=refusal,
        )
        assert attribute_names(PERSON_KIND) == ["description", "name"]
        assert await attribute_values(db, PERSON_KIND) == persons_before
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None

        await load_kinds(client, without_description, branch_name=registry.default_branch)
        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="SKIPPED",
                    schema_change="main:00009_testingperson_description_update",
                    left_out=[("ELEMENT_PROPERTY TestingPerson.description.label", "REMOVED_ON_BRANCH")],
                ),
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="SKIPPED",
                    schema_change="main:00010_testingperson_description_remove",
                    left_out=[("ELEMENT_REMOVE TestingPerson.description", "ALREADY_REMOVED_ON_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="removal-of-a-changed-attribute:00009_testingperson_description_remove",
                    left_out=[("ELEMENT_REMOVE TestingPerson.description", "ALREADY_REMOVED_ON_DEFAULT_BRANCH")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.remove", path="schema/TestingPerson/description")
            ],
        )
        assert attribute_names(PERSON_KIND) == ["name"]
        assert await stored_attribute_names(db, PERSON_KIND) == ["name"]
        assert await attribute_values(db, PERSON_KIND) == {"john": {}, "jane": {}, "jack": {}}
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attribute_that_both_branches_add_with_another_kind_stays_refused_once_the_branch_sets_the_kind_of_the_default_branch(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
        schema_interior_base: dict[str, Any],
    ) -> None:
        as_number = with_attribute(schema_interior_base, name="asset_tag", kind="Number", optional=True)
        as_text = with_attribute(schema_interior_base, name="asset_tag", kind="Text", optional=True)
        branch = await client.branch.create(branch_name="same-attribute-other-kind")
        await load_kinds(client, as_number, branch_name=branch.name)
        await create_node(client, INTERIOR_KIND, branch_name=branch.name, material="leather")
        await load_kinds(client, as_text, branch_name=registry.default_branch)
        await create_node(client, INTERIOR_KIND, material="fabric", asset_tag="I-1")

        messages = await merge_refusal(client, branch.name)

        # Each direction refuses its own schema change, and the two have the same summary and the same version.
        refusal = (
            "Schema change 'testinginterior_asset_tag_add' (version 11): Both branches added the attribute "
            "'asset_tag' of 'TestingInterior'. Remove it on the branch, or rename it on the branch.\n"
            "Schema change 'testinginterior_asset_tag_add' (version 11): Both branches added the attribute "
            "'asset_tag' of 'TestingInterior'. Remove it on the branch, or rename it on the branch."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00011_testinginterior_asset_tag_add",
                    operations=["ELEMENT_ADD TestingInterior.asset_tag"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="same-attribute-other-kind:00011_testinginterior_asset_tag_add",
                    operations=["ELEMENT_ADD TestingInterior.asset_tag"],
                ),
            ],
            error=refusal,
        )
        assert await attribute_values(db, INTERIOR_KIND, key="material") == {
            "vinyl": {"asset_tag": None},
            "fabric": {"asset_tag": "I-1"},
        }
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None

        await load_kinds(client, as_text, branch_name=branch.name)
        messages = await merge_refusal(client, branch.name)

        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00011_testinginterior_asset_tag_add",
                    operations=["ELEMENT_ADD TestingInterior.asset_tag"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="same-attribute-other-kind:00011_testinginterior_asset_tag_add",
                    operations=["ELEMENT_ADD TestingInterior.asset_tag"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="same-attribute-other-kind:00012_testinginterior_asset_tag_update",
                    operations=["ELEMENT_PROPERTY TestingInterior.asset_tag.kind"],
                ),
            ],
            error=refusal,
        )
        # Each branch gave the interior from before the branch an attribute of its own.
        assert await _branches_with_attribute(db, default_branch_dataset.interior_id, "asset_tag") == [
            "main",
            "same-attribute-other-kind",
        ]
        assert attribute_names(INTERIOR_KIND) == ["asset_tag", "material"]
        assert await stored_attribute_names(db, INTERIOR_KIND) == ["asset_tag", "material"]
        assert await attribute_values(db, INTERIOR_KIND, key="material") == {
            "vinyl": {"asset_tag": None},
            "fabric": {"asset_tag": "I-1"},
        }
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[INTERIOR_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attribute_that_both_branches_add_with_another_kind_merges_once_the_branch_removes_it(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch_dataset: DefaultBranchDataset,
        schema_manufacturer_base: dict[str, Any],
    ) -> None:
        manufacturer = with_attribute(
            without_attribute(schema_manufacturer_base, "description"), name="country", kind="Text", optional=True
        )
        as_number = with_attribute(manufacturer, name="asset_tag", kind="Number", optional=True)
        branch = await client.branch.create(branch_name="same-attribute-removed")
        await load_kinds(client, as_number, branch_name=branch.name)
        await load_kinds(
            client,
            with_attribute(manufacturer, name="asset_tag", kind="Text", optional=True),
            branch_name=registry.default_branch,
        )
        await create_node(client, MANUFACTURER_KIND_01, name="citroen", country="FR", asset_tag="M-1")
        attribute_ids = {
            registry.schema.get(name=kind, branch=registry.default_branch, duplicate=False)
            .get_attribute(name="asset_tag")
            .id
            for kind in (INTERIOR_KIND, MANUFACTURER_KIND_01)
        }

        messages = await merge_refusal(client, branch.name)

        assert messages == [
            "Schema change 'testingmanufacturer_asset_tag_add' (version 12): Both branches added the attribute "
            "'asset_tag' of 'TestingManufacturer'. Remove it on the branch, or rename it on the branch.\n"
            "Schema change 'testingmanufacturer_asset_tag_add' (version 12): Both branches added the attribute "
            "'asset_tag' of 'TestingManufacturer'. Remove it on the branch, or rename it on the branch."
        ]
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN

        await load_kinds(client, without_attribute(as_number, "asset_tag"), branch_name=branch.name)
        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00012_testingmanufacturer_asset_tag_add",
                    operations=["ELEMENT_ADD TestingManufacturer.asset_tag"],
                    # The branch created no manufacturer, and the two that it changed hold the attribute on the default branch.
                    migrations=[
                        MergeMigration(
                            name="node.attribute.add", path="schema/TestingManufacturer/asset_tag", nbr_nodes=0
                        )
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="same-attribute-removed:00012_testingmanufacturer_asset_tag_add",
                    left_out=[("ELEMENT_ADD TestingManufacturer.asset_tag", "ADDED_AND_REMOVED_ON_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="same-attribute-removed:00013_testingmanufacturer_asset_tag_remove",
                    left_out=[("ELEMENT_REMOVE TestingManufacturer.asset_tag", "ADDED_AND_REMOVED_ON_BRANCH")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingManufacturer/asset_tag")
            ],
        )
        schema_vertices = await NodeManager.query(
            db=db, schema="SchemaAttribute", branch=registry.default_branch, filters={"name__value": "asset_tag"}
        )
        assert len(schema_vertices) == 2
        assert {vertex.id for vertex in schema_vertices} == attribute_ids
        assert attribute_names(MANUFACTURER_KIND_01) == ["asset_tag", "country", "name"]
        assert await stored_attribute_names(db, MANUFACTURER_KIND_01) == ["asset_tag", "country", "name"]
        assert await attribute_values(db, MANUFACTURER_KIND_01) == {
            "renault": {"country": "unknown", "asset_tag": None},
            "peugeot": {"country": "unknown", "asset_tag": None},
            "citroen": {"country": "FR", "asset_tag": "M-1"},
        }
        await verify_graph(db=db, kinds=[MANUFACTURER_KIND_01, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attribute_that_both_branches_add_with_another_kind_merges_under_the_name_that_the_branch_then_gives_it(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch_dataset: DefaultBranchDataset,
        schema_person_base: dict[str, Any],
    ) -> None:
        person = without_attribute(without_attribute(schema_person_base, "height"), "description")
        as_number = with_attribute(person, name="asset_tag", kind="Number", optional=True)
        branch = await client.branch.create(branch_name="same-attribute-renamed")
        await load_kinds(client, as_number, branch_name=branch.name)
        await create_node(client, PERSON_KIND, branch_name=branch.name, name="jim", asset_tag=12)
        await load_kinds(
            client,
            with_attribute(person, name="asset_tag", kind="Text", optional=True),
            branch_name=registry.default_branch,
        )
        await create_node(client, PERSON_KIND, name="joe", asset_tag="P-9")

        messages = await merge_refusal(client, branch.name)

        assert messages == [
            "Schema change 'testingperson_asset_tag_add' (version 13): Both branches added the attribute "
            "'asset_tag' of 'TestingPerson'. Remove it on the branch, or rename it on the branch.\n"
            "Schema change 'testingperson_asset_tag_add' (version 13): Both branches added the attribute "
            "'asset_tag' of 'TestingPerson'. Remove it on the branch, or rename it on the branch."
        ]
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN

        await load_kinds(
            client,
            with_renamed_attribute(as_number, branch_name=branch.name, name="asset_tag", new_name="tag"),
            branch_name=branch.name,
        )
        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00013_testingperson_asset_tag_add",
                    operations=["ELEMENT_ADD TestingPerson.asset_tag"],
                    # The person that the branch created.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingPerson/asset_tag", nbr_nodes=1)
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00014_testingperson_tag_add",
                    operations=["ELEMENT_ADD TestingPerson.tag"],
                    # The person that the default branch created after the branch was created.
                    migrations=[
                        MergeMigration(name="node.attribute.add", path="schema/TestingPerson/tag", nbr_nodes=1)
                    ],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="same-attribute-renamed:00014_testingperson_asset_tag_update",
                    left_out=[("ELEMENT_PROPERTY TestingPerson.asset_tag.name", "INCLUDED_IN_ADDITION")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingPerson/asset_tag"),
                MergeValidation(constraint_name="node.attribute.add", path="schema/TestingPerson/tag"),
            ],
        )
        assert attribute_names(PERSON_KIND) == ["asset_tag", "name", "tag"]
        assert await stored_attribute_names(db, PERSON_KIND) == ["asset_tag", "name", "tag"]
        assert await attribute_values(db, PERSON_KIND) == {
            "john": {"asset_tag": None, "tag": None},
            "jane": {"asset_tag": None, "tag": None},
            "jack": {"asset_tag": None, "tag": None},
            "jim": {"asset_tag": None, "tag": 12},
            "joe": {"asset_tag": "P-9", "tag": None},
        }
        await verify_graph(db=db, kinds=[PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_attribute_that_both_branches_add_with_one_definition_is_refused_before_any_write(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        with_serial = kind_with("Car", {"name": "serial", "kind": "Text", "optional": True})
        megane_id = default_branch_dataset.car_ids["megane"]
        branch = await client.branch.create(branch_name="same-attribute-same-definition")
        await load_kinds(client, with_serial, branch_name=branch.name)
        await client.schema.get(kind=CAR_KIND, branch=branch.name, refresh=True)
        megane = await client.get(kind=CAR_KIND, id=megane_id, branch=branch.name)
        megane.serial.value = "B-1"
        await megane.save()
        await load_kinds(client, with_serial, branch_name=registry.default_branch)
        await client.schema.get(kind=CAR_KIND, branch=registry.default_branch, refresh=True)
        clio = await client.get(kind=CAR_KIND, id=default_branch_dataset.car_ids["clio"])
        clio.serial.value = "M-2"
        await clio.save()
        cars_before = await attribute_values(db, CAR_KIND)

        messages = await merge_refusal(client, branch.name)

        # Each direction refuses its own schema change, and the two have the same summary and the same version.
        refusal = (
            "Schema change 'testingcar_serial_add' (version 15): Both branches added the attribute 'serial' of "
            "'TestingCar'. Remove it on the branch, or rename it on the branch.\n"
            "Schema change 'testingcar_serial_add' (version 15): Both branches added the attribute 'serial' of "
            "'TestingCar'. Remove it on the branch, or rename it on the branch."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00015_testingcar_serial_add",
                    operations=["ELEMENT_ADD TestingCar.serial"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="same-attribute-same-definition:00015_testingcar_serial_add",
                    operations=["ELEMENT_ADD TestingCar.serial"],
                ),
            ],
            error=refusal,
        )
        # Each branch gave the car from before the branch an attribute of its own.
        assert await _branches_with_attribute(db, megane_id, "serial") == ["main", "same-attribute-same-definition"]
        cars_after = await attribute_values(db, CAR_KIND)
        assert cars_after == cars_before
        assert {name: values["serial"] for name, values in cars_after.items()} == {
            "megane": None,
            "clio": "M-2",
            "zoe": None,
            "twingo": None,
        }
        assert attribute_names(CAR_KIND) == ["description", "mileage", "name", "nbr_seats", "paint", "serial"]
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[CAR_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_relationship_that_both_branches_add_merges_once_the_branch_removes_it(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        with_contacts = with_relationship(
            kind_with("Manufacturer"),
            name="contacts",
            kind="Generic",
            optional=True,
            peer=PERSON_KIND,
            cardinality="many",
        )
        renault_id = default_branch_dataset.manufacturer_id
        branch = await client.branch.create(branch_name="same-relationship")
        await load_kinds(client, with_contacts, branch_name=branch.name)
        await client.schema.get(kind=MANUFACTURER_KIND_01, branch=branch.name, refresh=True)
        renault = await client.get(kind=MANUFACTURER_KIND_01, id=renault_id, branch=branch.name)
        await renault.contacts.fetch()
        renault.contacts.add(default_branch_dataset.person_ids["john"])
        await renault.save()
        await load_kinds(client, with_contacts, branch_name=registry.default_branch)

        messages = await merge_refusal(client, branch.name)

        # Each direction refuses its own schema change, and the two have the same summary and the same version.
        refusal = (
            "Schema change 'testingmanufacturer_contacts_add' (version 16): Both branches added the relationship "
            "'contacts' of 'TestingManufacturer'. Remove it on the branch.\n"
            "Schema change 'testingmanufacturer_contacts_add' (version 16): Both branches added the relationship "
            "'contacts' of 'TestingManufacturer'. Remove it on the branch."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00016_testingmanufacturer_contacts_add",
                    operations=["ELEMENT_ADD TestingManufacturer.contacts"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="same-relationship:00016_testingmanufacturer_contacts_add",
                    operations=["ELEMENT_ADD TestingManufacturer.contacts"],
                ),
            ],
            error=refusal,
        )
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN

        await load_kinds(client, without_relationship(with_contacts, "contacts"), branch_name=branch.name)
        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00016_testingmanufacturer_contacts_add",
                    operations=["ELEMENT_ADD TestingManufacturer.contacts"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="same-relationship:00016_testingmanufacturer_contacts_add",
                    left_out=[("ELEMENT_ADD TestingManufacturer.contacts", "ADDED_AND_REMOVED_ON_BRANCH")],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="same-relationship:00017_testingmanufacturer_contacts_remove",
                    left_out=[("ELEMENT_REMOVE TestingManufacturer.contacts", "ADDED_AND_REMOVED_ON_BRANCH")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.relationship.add", path="schema/TestingManufacturer/contacts")
            ],
        )
        manufacturer_schema = registry.schema.get(
            name=MANUFACTURER_KIND_01, branch=registry.default_branch, duplicate=False
        )
        assert manufacturer_schema.relationship_names.count("contacts") == 1
        await client.schema.get(kind=MANUFACTURER_KIND_01, branch=registry.default_branch, refresh=True)
        renault = await client.get(kind=MANUFACTURER_KIND_01, id=renault_id, include=["contacts"])
        assert [peer.id for peer in renault.contacts.peers] == []
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[MANUFACTURER_KIND_01, PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_two_relationships_that_each_branch_renamed_to_one_name_are_refused_before_any_write(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        john_id = default_branch_dataset.person_ids["john"]
        megane_id = default_branch_dataset.car_ids["megane"]
        tag = with_relationship(
            with_relationship(
                kind_with("Tag"), name="cars", kind="Generic", optional=True, peer=CAR_KIND, cardinality="many"
            ),
            name="persons",
            kind="Generic",
            optional=True,
            peer=PERSON_KIND,
            cardinality="many",
        )
        tag_id = await create_node(client, TAG_KIND, label="shared", cars=[megane_id], persons=[john_id])
        branch = await client.branch.create(branch_name="two-relationships-one-name")
        await load_kinds(
            client,
            with_renamed_relationship(tag, branch_name=branch.name, name="cars", new_name="items"),
            branch_name=branch.name,
        )
        await load_kinds(
            client,
            with_renamed_relationship(tag, branch_name=registry.default_branch, name="persons", new_name="items"),
            branch_name=registry.default_branch,
        )

        messages = await merge_refusal(client, branch.name)

        refusal = (
            "Schema change 'testingtag_persons_update' (version 17): The branch renamed the relationship 'cars' of "
            "'TestingTag' to 'items', and the default branch renamed the relationship 'persons' of 'TestingTag' to "
            "'items'. Make the branch's changes again on a new branch without the rename.\n"
            "Schema change 'testingtag_cars_update' (version 17): The branch renamed the relationship 'cars' of "
            "'TestingTag' to 'items', and the default branch renamed the relationship 'persons' of 'TestingTag' to "
            "'items'. Make the branch's changes again on a new branch without the rename."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00017_testingtag_persons_update",
                    operations=["ELEMENT_PROPERTY TestingTag.persons.name"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="two-relationships-one-name:00017_testingtag_cars_update",
                    operations=["ELEMENT_PROPERTY TestingTag.cars.name"],
                ),
            ],
            error=refusal,
        )
        assert relationship_names(TAG_KIND) == ["cars", "items", "member_of_groups", "profiles", "subscriber_of_groups"]
        assert await stored_relationship_identifiers(db, TAG_KIND, "items") == ["testingperson__testingtag"]
        await client.schema.get(kind=TAG_KIND, branch=registry.default_branch, refresh=True)
        shared = await client.get(kind=TAG_KIND, id=tag_id, include=["cars", "items"])
        assert [peer.id for peer in shared.items.peers] == [john_id]
        assert [peer.id for peer in shared.cars.peers] == [megane_id]
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[TAG_KIND, CAR_KIND, PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_relationship_that_both_branches_renamed_to_one_name_is_refused_before_any_write(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        john_id = default_branch_dataset.person_ids["john"]
        manufacturer = with_relationship(
            kind_with("Manufacturer"),
            name="customers",
            kind="Generic",
            optional=True,
            peer=PERSON_KIND,
            cardinality="many",
            identifier="person__manufacturer",
        )
        dacia_id = await create_node(client, MANUFACTURER_KIND_01, name="dacia", customers=[john_id])
        branch = await client.branch.create(branch_name="relationship-renamed-on-both")
        await load_kinds(
            client,
            with_renamed_relationship(manufacturer, branch_name=branch.name, name="customers", new_name="clients"),
            branch_name=branch.name,
        )
        await client.schema.get(kind=MANUFACTURER_KIND_01, branch=branch.name, refresh=True)
        dacia = await client.get(kind=MANUFACTURER_KIND_01, id=dacia_id, branch=branch.name)
        await dacia.clients.fetch()
        dacia.clients.add(default_branch_dataset.person_ids["jane"])
        await dacia.save()
        await load_kinds(
            client,
            with_renamed_relationship(
                manufacturer, branch_name=registry.default_branch, name="customers", new_name="clients"
            ),
            branch_name=registry.default_branch,
        )

        messages = await merge_refusal(client, branch.name)

        # Each direction refuses its own schema change, and the two have the same summary and the same version.
        refusal = (
            "Schema change 'testingmanufacturer_customers_update' (version 18): Both branches renamed the "
            "relationship 'customers' of 'TestingManufacturer' to 'clients'. Make the branch's changes again on a new "
            "branch without the rename.\n"
            "Schema change 'testingmanufacturer_customers_update' (version 18): Both branches renamed the "
            "relationship 'customers' of 'TestingManufacturer' to 'clients'. Make the branch's changes again on a new "
            "branch without the rename."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00018_testingmanufacturer_customers_update",
                    operations=["ELEMENT_PROPERTY TestingManufacturer.customers.name"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="relationship-renamed-on-both:00018_testingmanufacturer_customers_update",
                    operations=["ELEMENT_PROPERTY TestingManufacturer.customers.name"],
                ),
            ],
            error=refusal,
        )
        assert relationship_names(MANUFACTURER_KIND_01) == [
            "cars",
            "clients",
            "contacts",
            "member_of_groups",
            "profiles",
            "subscriber_of_groups",
        ]
        assert await stored_relationship_identifiers(db, MANUFACTURER_KIND_01, "clients") == ["person__manufacturer"]
        await client.schema.get(kind=MANUFACTURER_KIND_01, branch=registry.default_branch, refresh=True)
        dacia = await client.get(kind=MANUFACTURER_KIND_01, id=dacia_id, include=["clients"])
        assert [peer.id for peer in dacia.clients.peers] == [john_id]
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        await verify_graph(db=db, kinds=[MANUFACTURER_KIND_01, PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

    async def test_relationship_that_the_branch_adds_under_the_name_of_a_rename_of_the_default_branch_merges_once_the_branch_renames_it(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        default_branch_dataset: DefaultBranchDataset,
    ) -> None:
        john_id = default_branch_dataset.person_ids["john"]
        megane_id = default_branch_dataset.car_ids["megane"]
        with_cars = with_relationship(
            kind_with("Interior"), name="cars", kind="Generic", optional=True, peer=CAR_KIND, cardinality="many"
        )
        with_links = with_relationship(
            kind_with("Interior"), name="links", kind="Generic", optional=True, peer=PERSON_KIND, cardinality="many"
        )
        wool_id = await create_node(client, INTERIOR_KIND, material="wool", cars=[megane_id])
        branch = await client.branch.create(branch_name="relationship-under-a-renamed-name")
        await load_kinds(client, with_links, branch_name=branch.name)
        await client.schema.get(kind=INTERIOR_KIND, branch=branch.name, refresh=True)
        wool = await client.get(kind=INTERIOR_KIND, id=wool_id, branch=branch.name)
        await wool.links.fetch()
        wool.links.add(john_id)
        await wool.save()
        await load_kinds(
            client,
            with_renamed_relationship(with_cars, branch_name=registry.default_branch, name="cars", new_name="links"),
            branch_name=registry.default_branch,
        )

        messages = await merge_refusal(client, branch.name)

        assert messages == [
            "Schema change 'testinginterior_cars_update' (version 19): The branch added the relationship 'links' of "
            "'TestingInterior', and the default branch renamed the relationship 'cars' of 'TestingInterior' to 'links'. "
            "Remove 'links' on the branch, or rename it on the branch.\n"
            "Schema change 'testinginterior_links_add' (version 19): The branch added the relationship 'links' of "
            "'TestingInterior', and the default branch renamed the relationship 'cars' of 'TestingInterior' to 'links'. "
            "Remove 'links' on the branch, or rename it on the branch."
        ]
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN

        await load_kinds(
            client,
            with_renamed_relationship(with_links, branch_name=branch.name, name="links", new_name="owners"),
            branch_name=branch.name,
        )
        await client.branch.merge(branch_name=branch.name)

        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="APPLIED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="APPLIED",
                    schema_change="main:00019_testinginterior_cars_update",
                    operations=["ELEMENT_PROPERTY TestingInterior.cars.name"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="APPLIED",
                    schema_change="main:00020_testinginterior_owners_add",
                    operations=["ELEMENT_ADD TestingInterior.owners"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="SKIPPED",
                    schema_change="relationship-under-a-renamed-name:00020_testinginterior_links_update",
                    left_out=[("ELEMENT_PROPERTY TestingInterior.links.name", "INCLUDED_IN_ADDITION")],
                ),
            ],
            final_validations=[
                MergeValidation(constraint_name="node.relationship.add", path="schema/TestingInterior/owners"),
                MergeValidation(constraint_name="relationship.name.update", path="schema/TestingInterior/links/name"),
            ],
        )
        assert relationship_names(INTERIOR_KIND) == [
            "links",
            "member_of_groups",
            "owners",
            "profiles",
            "subscriber_of_groups",
        ]
        assert await stored_relationship_identifiers(db, INTERIOR_KIND, "links") == ["testingcar__testinginterior"]
        assert await stored_relationship_identifiers(db, INTERIOR_KIND, "owners") == ["testinginterior__testingperson"]
        await client.schema.get(kind=INTERIOR_KIND, branch=registry.default_branch, refresh=True)
        wool = await client.get(kind=INTERIOR_KIND, id=wool_id, include=["links", "owners"])
        assert [peer.id for peer in wool.links.peers] == [megane_id]
        assert [peer.id for peer in wool.owners.peers] == [john_id]
        assert await stored_branch_status(db, branch.name) == BranchStatus.MERGED
        await verify_graph(db=db, kinds=[INTERIOR_KIND, CAR_KIND, PERSON_KIND, *INTERNAL_SCHEMA_NODE_KINDS])

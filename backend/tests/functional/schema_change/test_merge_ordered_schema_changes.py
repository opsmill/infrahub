from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.branch.enums import BranchStatus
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
    load_kinds,
    merge_refusal,
    read_merge_application,
    stored_attribute_names,
    stored_branch_status,
    with_attribute,
    with_renamed_attribute,
    without_attribute,
)

if TYPE_CHECKING:
    from fast_depends import Provider
    from infrahub_sdk import InfrahubClient

    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices

GLOBAL_BRANCH = "-global-"
ATTRIBUTE_RENAME_MIGRATION_QUERY = "migration_attribute_name_update_01"
DATABASE_MESSAGE = "Neo.DatabaseError.Statement.ExecutionFailed: could not rename the attribute"


@dataclass(frozen=True)
class DefaultBranchDataset:
    """The nodes that the default branch holds before any scenario: two persons, one manufacturer and two cars."""

    person_ids: dict[str, str]
    manufacturer_id: str
    car_ids: dict[str, str]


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


class TestMergeOfOrderedSchemaChanges(TestSchemaLifecycleBase):
    """Merges of a branch that holds schema changes, through the `BranchMerge` mutation.

    The tests run in the order written: the second merges the branch again after the merge of the first failed.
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
    ) -> DefaultBranchDataset:
        await store_default_branch_schema(db=db)
        await load_kinds(
            client, schema_person_base, schema_car_base, schema_manufacturer_base, branch_name=registry.default_branch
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
        return DefaultBranchDataset(person_ids=person_ids, manufacturer_id=manufacturer_id, car_ids=car_ids)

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
            "Failed to merge branch 'three-schema-changes': the schema revision 'testingcar_color_update' (version 3) "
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

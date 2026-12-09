from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from infrahub_sdk.exceptions import GraphQLError

from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import HashableModelState, RelationshipCardinality
from infrahub.core.merge.write_blocker import MergeWriteBlocker
from infrahub.core.schema import AttributeSchema, NodeSchema, RelationshipSchema, SchemaRoot
from infrahub.core.schema.definitions.core.artifact import core_artifact_target
from infrahub.core.schema.definitions.core.lineage import lineage_owner, lineage_source
from tests.functional.schema_change.shared import (
    MergeApplication,
    MergeStep,
    merge_refusal,
    read_merge_application,
    stored_branch_status,
)
from tests.helpers.schema import CAR_SCHEMA, SNOW_TICKET_SCHEMA, load_schema
from tests.helpers.schema.car import CAR
from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.branch import BranchData
    from infrahub_sdk.node.node import InfrahubNode

    from infrahub.core.protocols import CoreAccount
    from infrahub.database import InfrahubDatabase
    from infrahub.services import InfrahubServices


class TestLoadOnBranchAndMain(TestInfrahubApp):
    @pytest.fixture(scope="class")
    async def load_schema(self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient) -> None:
        internal_schema_root = SchemaRoot(version="1.0", generics=[lineage_source, lineage_owner, core_artifact_target])
        await load_schema(db=db, schema=internal_schema_root, branch_name=default_branch.name, update_db=True)

        schema_root = CAR_SCHEMA.duplicate()
        schema_root.version = "1.0"
        response = await client.schema.load(schemas=[schema_root.model_dump()])
        assert len(response.errors) == 0, response.errors

    @pytest.fixture(scope="class")
    async def car_schema_updated(self) -> NodeSchema:
        car_schema = CAR.model_copy(deep=True)
        car_schema.attributes.append(AttributeSchema(name="smell", kind="Text", optional=True))
        car_schema.relationships.append(
            RelationshipSchema(
                name="partner_car", peer="TestingCar", optional=True, cardinality=RelationshipCardinality.ONE
            )
        )
        return car_schema

    @pytest.fixture(scope="class")
    async def branch(self, client: InfrahubClient) -> BranchData:
        return await client.branch.create(branch_name="duplicated_schema")

    @pytest.fixture(scope="class")
    async def load_schema_on_branch(
        self,
        client: InfrahubClient,
        load_schema: None,
        car_schema_updated: NodeSchema,
        branch: BranchData,
    ) -> None:
        schema_root = SchemaRoot(nodes=[car_schema_updated], version="1.0")
        response = await client.schema.load(schemas=[schema_root.model_dump()], branch=branch.name)
        assert len(response.errors) == 0, response.errors

    @pytest.fixture(scope="class")
    async def load_schema_on_main(
        self, client: InfrahubClient, load_schema: None, car_schema_updated: NodeSchema, default_branch: Branch
    ) -> None:
        schema_root = SchemaRoot(nodes=[car_schema_updated], version="1.0")
        response = await client.schema.load(schemas=[schema_root.model_dump()], branch=default_branch.name)
        assert len(response.errors) == 0, response.errors

    async def _load_data(self, client: InfrahubClient, branch_name: str) -> dict[str, InfrahubNode]:
        manufacturer = await client.create(
            branch=branch_name, kind="TestingManufacturer", name=f"car-maker-{branch_name}"
        )
        await manufacturer.save()
        person = await client.create(branch=branch_name, kind="TestingPerson", name=f"person-{branch_name}")
        await person.save()
        car_1 = await client.create(
            branch=branch_name,
            kind="TestingCar",
            name=f"car-1-{branch_name}",
            manufacturer=manufacturer,
            owner=person,
            color="blurple",
            smell="good",
        )
        await car_1.save()
        car_2 = await client.create(
            branch=branch_name,
            kind="TestingCar",
            name=f"car-2-{branch_name}",
            manufacturer=manufacturer,
            owner=person,
            color="deep-blurple",
            partner_car=car_1.id,
            smell="bad",
        )
        await car_2.save()
        return {
            "manufacturer": manufacturer,
            "person": person,
            "car_1": car_1,
            "car_2": car_2,
        }

    async def test_rebase_fails_with_duplicates(
        self,
        client: InfrahubClient,
        default_branch: Branch,
        load_schema_on_branch: None,
        load_schema_on_main: None,
        branch: BranchData,
    ) -> None:
        car_schema_main = await client.schema.get(kind="TestingCar", branch=default_branch.name, refresh=True)
        car_attributes_by_name_main = {attr.name: attr for attr in car_schema_main.attributes}
        smell_attr_main = car_attributes_by_name_main["smell"]
        car_relationships_by_name_main = {rel.name: rel for rel in car_schema_main.relationships}
        partner_car_rel_main = car_relationships_by_name_main["partner_car"]
        car_schema_branch = await client.schema.get(kind="TestingCar", branch=branch.name, refresh=True)
        car_attributes_by_name_branch = {attr.name: attr for attr in car_schema_branch.attributes}
        smell_attr_branch = car_attributes_by_name_branch["smell"]
        car_relationships_by_name_branch = {rel.name: rel for rel in car_schema_branch.relationships}
        partner_car_rel_branch = car_relationships_by_name_branch["partner_car"]

        with pytest.raises(GraphQLError) as excinfo:
            await client.branch.rebase(branch_name=branch.name)

        [error] = excinfo.value.errors
        car_id = car_schema_main.id
        expected_violations = [
            (kind, field.id, detail)
            for kind, fields, name in (
                ("SchemaAttribute", (smell_attr_main, smell_attr_branch), "smell"),
                ("SchemaRelationship", (partner_car_rel_main, partner_car_rel_branch), "partner_car"),
            )
            for field in fields
            for detail in (f"name.value='{name}'", f"node.id='{car_id}',node.id={car_id}")
        ]
        assert sorted(error["message"].split(",\n")) == sorted(
            f"Node-level 'uniqueness_constraints' constraint violation on schema '{kind}'. Node ({kind}: {node_id}) is "
            f"not compliant. The error relates to field {detail}. for constraint node.uniqueness_constraints.update "
            f"uniqueness_constraints uniqueness_constraints and node {node_id} {kind}"
            for kind, node_id, detail in expected_violations
        )

    async def test_merge_is_refused_with_duplicates(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        service: InfrahubServices,
        default_branch: Branch,
        load_schema_on_branch: None,
        load_schema_on_main: None,
        branch: BranchData,
    ) -> None:
        car_schema_before = await client.schema.get(kind="TestingCar", branch=default_branch.name, refresh=True)
        field_ids_before = {
            field.name: field.id
            for field in [*car_schema_before.attributes, *car_schema_before.relationships]
            if field.name in {"smell", "partner_car"}
        }
        assert len(field_ids_before) == 2

        messages = await merge_refusal(client, branch.name)

        # Each direction refuses its own schema change, and the two have the same summary and the same version.
        refusal = (
            "Schema change 'testingcar_smell_add_and_1_more' (version 2): Both branches added the attribute 'smell' of "
            "'TestingCar'. Remove it on the branch, or rename it on the branch.\n"
            "Schema change 'testingcar_smell_add_and_1_more' (version 2): Both branches added the attribute 'smell' of "
            "'TestingCar'. Remove it on the branch, or rename it on the branch."
        )
        assert messages == [refusal]
        assert await read_merge_application(client=client, db=db, source_branch=branch.name) == MergeApplication(
            status="REFUSED",
            steps=[
                MergeStep(
                    direction="DEFAULT_ON_BRANCH",
                    status="NOT_REACHED",
                    schema_change="main:00002_testingcar_smell_add_and_1_more",
                    operations=["ELEMENT_ADD TestingCar.smell", "ELEMENT_ADD TestingCar.partner_car"],
                ),
                MergeStep(
                    direction="BRANCH_ON_DEFAULT",
                    status="NOT_REACHED",
                    schema_change="duplicated_schema:00002_testingcar_smell_add_and_1_more",
                    operations=["ELEMENT_ADD TestingCar.smell", "ELEMENT_ADD TestingCar.partner_car"],
                ),
            ],
            error=refusal,
        )
        assert await stored_branch_status(db, branch.name) == BranchStatus.OPEN
        assert await MergeWriteBlocker(cache=service.cache).get() is None
        car_schema_after = await client.schema.get(kind="TestingCar", branch=default_branch.name, refresh=True)
        assert [attribute.name for attribute in car_schema_after.attributes].count("smell") == 1
        assert [relationship.name for relationship in car_schema_after.relationships].count("partner_car") == 1
        assert {
            field.name: field.id
            for field in [*car_schema_after.attributes, *car_schema_after.relationships]
            if field.name in {"smell", "partner_car"}
        } == field_ids_before

    async def test_merge_succeeds_after_schema_duplicates_are_deleted(
        self, client: InfrahubClient, default_branch: Branch, branch: BranchData, car_schema_updated: NodeSchema
    ) -> None:
        car_schema_branch = await client.schema.get(kind="TestingCar", branch=branch.name, refresh=True)
        car_attributes_by_name_branch = {attr.name: attr for attr in car_schema_branch.attributes}
        smell_attr_branch = car_attributes_by_name_branch["smell"]
        car_relationships_by_name_branch = {rel.name: rel for rel in car_schema_branch.relationships}
        partner_car_rel_branch = car_relationships_by_name_branch["partner_car"]

        fixed_car_schema = car_schema_updated.duplicate()
        smell_attribute = fixed_car_schema.get_attribute("smell")
        smell_attribute.id = smell_attr_branch.id
        smell_attribute.state = HashableModelState.ABSENT
        partner_car_relationship = fixed_car_schema.get_relationship("partner_car")
        partner_car_relationship.id = partner_car_rel_branch.id
        partner_car_relationship.state = HashableModelState.ABSENT

        schema_root = SchemaRoot(nodes=[fixed_car_schema], version="1.0")
        response = await client.schema.load(schemas=[schema_root.model_dump()], branch=branch.name)
        assert len(response.errors) == 0, response.errors

        is_success = await client.branch.merge(branch_name=branch.name)
        assert is_success

        car_schema_branch = await client.schema.get(kind="TestingCar", branch=default_branch.name, refresh=True)
        car_attribute_names = {attr.name for attr in car_schema_branch.attributes}
        assert "smell" in car_attribute_names
        car_relationship_names = {rel.name for rel in car_schema_branch.relationships}
        assert "partner_car" in car_relationship_names

        loaded_nodes_map = await self._load_data(client, default_branch.name)
        cars = [loaded_nodes_map["car_1"], loaded_nodes_map["car_2"]]
        for car in cars:
            fresh_car = await client.get(kind="TestingCar", id=car.id)
            assert fresh_car.smell.value == car.smell.value
            await fresh_car.partner_car.fetch()
            partner_car = cars[0] if car.id == cars[1].id else cars[1]
            assert fresh_car.partner_car.id == partner_car.id

    async def test_load_schema_on_branch_alternate_user(
        self,
        db: InfrahubDatabase,
        client: InfrahubClient,
        bot_client: InfrahubClient,
        load_schema: None,
        admin_account: CoreAccount,
        bot_account: CoreAccount,
    ) -> None:
        branch_name = "user_feature_branch"
        await client.branch.create(branch_name=branch_name)

        schema_root = SNOW_TICKET_SCHEMA.duplicate()
        schema_root.version = "1.0"

        response = await bot_client.schema.load(schemas=[schema_root.model_dump()], branch=branch_name)
        assert len(response.errors) == 0, response.errors

        async with db.start_session() as dbs:
            feature_branch = await Branch.get_by_name(db=dbs, name=branch_name)
        assert feature_branch.created_by == admin_account.id
        assert feature_branch.updated_by == bot_account.id

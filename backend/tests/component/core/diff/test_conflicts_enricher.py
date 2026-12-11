import random
from uuid import uuid4

import pytest

from infrahub.core.branch import Branch
from infrahub.core.constants import DiffAction, InfrahubKind, RelationshipCardinality
from infrahub.core.constants.database import DatabaseEdgeType
from infrahub.core.diff.conflicts_enricher import ConflictsEnricher
from infrahub.core.diff.model.path import EnrichedDiffConflict, EnrichedDiffProperty, EnrichedDiffRoot
from infrahub.core.initialization import create_branch
from infrahub.core.ownership.fields import NODE_SOURCES_FIELD
from infrahub.core.schema import AttributeSchema, NodeSchema
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.helpers.diff_factories import (
    EnrichedAttributeFactory,
    EnrichedConflictFactory,
    EnrichedNodeFactory,
    EnrichedPropertyFactory,
    EnrichedRelationshipElementFactory,
    EnrichedRelationshipGroupFactory,
    EnrichedRootFactory,
)


class TestConflictsEnricher:
    def setup_method(self) -> None:
        self.base_branch = Branch(name="main")
        self.diff_branch = Branch(name="branch")
        self.from_time = Timestamp("2024-07-28T13:45:22Z")
        self.to_time = Timestamp()

    async def __call_system_under_test(
        self, db: InfrahubDatabase, base_enriched_diff: EnrichedDiffRoot, branch_enriched_diff: EnrichedDiffRoot
    ) -> None:
        conflicts_enricher = ConflictsEnricher(db=db)
        return await conflicts_enricher.add_conflicts_to_branch_diff(
            base_diff_root=base_enriched_diff, branch_diff_root=branch_enriched_diff
        )

    async def test_no_conflicts(self, db: InfrahubDatabase) -> None:
        base_root = EnrichedRootFactory.build(nodes=[])
        branch_root = EnrichedRootFactory.build(nodes=[])
        for diff_root in (base_root, branch_root):
            properties = {
                EnrichedPropertyFactory.build(property_type=property_type)
                for property_type in random.sample(list(DatabaseEdgeType), 3)
            }
            attribute = EnrichedAttributeFactory.build(properties=properties)
            diff_root.nodes = {EnrichedNodeFactory.build(attributes={attribute}, relationships=set())}

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for attr_prop in attribute.properties:
                    assert attr_prop.conflict is None
            for relationship in node.relationships:
                for element in relationship.relationships:
                    assert element.conflict is None
                    for element_prop in element.properties:
                        assert element_prop.conflict is None

    async def test_one_node_conflict(self, db: InfrahubDatabase) -> None:
        node_uuid = str(uuid4())
        node_kind = "SomethingSmelly"
        base_conflict_node = EnrichedNodeFactory.build(
            uuid=node_uuid, kind=node_kind, action=DiffAction.UPDATED, relationships=set()
        )
        base_nodes = {base_conflict_node, EnrichedNodeFactory.build(relationships=set())}
        branch_conflict_node = EnrichedNodeFactory.build(
            uuid=node_uuid, kind=node_kind, action=DiffAction.REMOVED, relationships=set()
        )
        branch_nodes = {branch_conflict_node, EnrichedNodeFactory.build(relationships=set())}
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            if node.uuid == node_uuid:
                assert node.conflict
                assert node.conflict == EnrichedDiffConflict(
                    uuid=node.conflict.uuid,
                    base_branch_action=DiffAction.UPDATED,
                    base_branch_value=None,
                    base_branch_changed_at=base_conflict_node.changed_at,
                    diff_branch_action=DiffAction.REMOVED,
                    diff_branch_value=None,
                    diff_branch_changed_at=branch_conflict_node.changed_at,
                    selected_branch=None,
                    resolvable=False,
                )
            else:
                assert node.conflict is None

    async def test_one_attribute_conflict(self, db: InfrahubDatabase) -> None:
        property_type = DatabaseEdgeType.HAS_OWNER
        attribute_name = "smell"
        node_uuid = str(uuid4())
        node_kind = "SomethingSmelly"
        base_conflict_property = EnrichedPropertyFactory.build(
            property_type=property_type, action=DiffAction.UPDATED, new_value="potato salad"
        )
        base_properties = {
            base_conflict_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_SOURCE),
        }
        base_attributes = {
            EnrichedAttributeFactory.build(),
            EnrichedAttributeFactory.build(properties=base_properties, name=attribute_name),
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                attributes=base_attributes,
                relationships=set(),
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property = EnrichedPropertyFactory.build(
            property_type=property_type, action=DiffAction.UPDATED, new_value="ham sandwich"
        )
        branch_properties = {
            branch_conflict_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        branch_attributes = {
            EnrichedAttributeFactory.build(),
            EnrichedAttributeFactory.build(properties=branch_properties, name=attribute_name),
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                attributes=branch_attributes,
                relationships=set(),
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for prop in attribute.properties:
                    if (
                        node.uuid == node_uuid
                        and attribute.name == attribute_name
                        and prop.property_type == property_type
                    ):
                        assert prop.conflict
                        assert prop.conflict == EnrichedDiffConflict(
                            uuid=prop.conflict.uuid,
                            base_branch_action=DiffAction.UPDATED,
                            base_branch_value=base_conflict_property.new_value,
                            base_branch_changed_at=base_conflict_property.changed_at,
                            diff_branch_action=DiffAction.UPDATED,
                            diff_branch_value=branch_conflict_property.new_value,
                            diff_branch_changed_at=branch_conflict_property.changed_at,
                            selected_branch=None,
                        )
                    else:
                        assert prop.conflict is None

    async def test_cardinality_one_conflicts(self, db: InfrahubDatabase, car_person_schema: SchemaBranch) -> None:
        branch = await create_branch(db=db, branch_name="branch")
        property_type = DatabaseEdgeType.IS_RELATED
        relationship_name = "owner"
        node_uuid = str(uuid4())
        node_kind = "TestCar"
        previous_peer_id = str(uuid4())
        new_base_peer_id = str(uuid4())
        base_conflict_property = EnrichedPropertyFactory.build(
            property_type=property_type,
            previous_value=previous_peer_id,
            new_value=new_base_peer_id,
            action=DiffAction.UPDATED,
        )
        base_properties = {
            base_conflict_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        base_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=new_base_peer_id, properties=base_properties, action=DiffAction.UPDATED
                    )
                },
                cardinality=RelationshipCardinality.ONE,
            )
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=base_relationships,
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property = EnrichedPropertyFactory.build(
            property_type=property_type, previous_value=previous_peer_id, new_value=None, action=DiffAction.REMOVED
        )
        branch_properties = {
            branch_conflict_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_OWNER),
        }
        branch_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=previous_peer_id, properties=branch_properties, action=DiffAction.REMOVED
                    )
                },
                cardinality=RelationshipCardinality.ONE,
            )
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=branch_relationships,
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes, diff_branch_name=branch.name)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for prop in attribute.properties:
                    assert prop.conflict is None
            for rel in node.relationships:
                for rel_element in rel.relationships:
                    if (
                        node.uuid == node_uuid
                        and rel.name == relationship_name
                        and rel_element.peer_id == previous_peer_id
                    ):
                        assert rel_element.conflict
                        assert rel_element.conflict == EnrichedDiffConflict(
                            uuid=rel_element.conflict.uuid,
                            base_branch_action=DiffAction.UPDATED,
                            base_branch_value=new_base_peer_id,
                            base_branch_changed_at=base_conflict_property.changed_at,
                            diff_branch_action=DiffAction.REMOVED,
                            diff_branch_value=None,
                            diff_branch_changed_at=branch_conflict_property.changed_at,
                            selected_branch=None,
                        )

    async def test_cardinality_many_conflicts(self, db: InfrahubDatabase, car_person_schema: SchemaBranch) -> None:
        branch = await create_branch(db=db, branch_name="branch")
        peer_id_1 = str(uuid4())
        peer_id_2 = str(uuid4())
        conflict_property_type_1 = DatabaseEdgeType.HAS_SOURCE
        conflict_property_type_2 = DatabaseEdgeType.HAS_OWNER
        previous_property_value_1 = str(uuid4())
        base_property_value_1 = str(uuid4())
        branch_property_value_1 = str(uuid4())
        previous_property_value_2 = str(uuid4())
        base_property_value_2 = str(uuid4())
        branch_property_value_2 = str(uuid4())
        relationship_name = "cars"
        node_uuid = str(uuid4())
        node_kind = "TestPerson"
        base_conflict_property_1 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_1,
            previous_value=previous_property_value_1,
            new_value=base_property_value_1,
            action=DiffAction.ADDED,
        )
        base_properties_1 = {
            base_conflict_property_1,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        base_conflict_property_2 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_2,
            previous_value=previous_property_value_2,
            new_value=base_property_value_2,
            action=DiffAction.UPDATED,
        )
        base_properties_2 = {
            base_conflict_property_2,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        base_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_1, properties=base_properties_1),
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_2, properties=base_properties_2),
                },
                cardinality=RelationshipCardinality.MANY,
            )
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=base_relationships,
            ),
            EnrichedNodeFactory.build(),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property_1 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_1,
            previous_value=previous_property_value_1,
            new_value=branch_property_value_1,
            action=DiffAction.UPDATED,
        )
        branch_properties_1 = {
            branch_conflict_property_1,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PART_OF),
        }
        branch_conflict_property_2 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_2,
            previous_value=previous_property_value_2,
            new_value=branch_property_value_2,
            action=DiffAction.REMOVED,
        )
        branch_properties_2 = {
            branch_conflict_property_2,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_ATTRIBUTE),
        }
        branch_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_1, properties=branch_properties_1),
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_2, properties=branch_properties_2),
                },
                cardinality=RelationshipCardinality.MANY,
            )
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=branch_relationships,
            ),
            EnrichedNodeFactory.build(),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes, diff_branch_name=branch.name)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for attr_prop in attribute.properties:
                    assert attr_prop.conflict is None
            for relationship in node.relationships:
                for element in relationship.relationships:
                    assert element.conflict is None
                    for element_prop in element.properties:
                        if (
                            node.uuid == node_uuid
                            and relationship.name == relationship_name
                            and element.peer_id == peer_id_1
                            and element_prop.property_type == conflict_property_type_1
                        ):
                            assert element_prop.conflict
                            assert element_prop.conflict == EnrichedDiffConflict(
                                uuid=element_prop.conflict.uuid,
                                base_branch_action=DiffAction.ADDED,
                                base_branch_value=base_property_value_1,
                                base_branch_changed_at=base_conflict_property_1.changed_at,
                                diff_branch_action=DiffAction.UPDATED,
                                diff_branch_value=branch_property_value_1,
                                diff_branch_changed_at=branch_conflict_property_1.changed_at,
                                selected_branch=None,
                            )
                        elif (
                            node.uuid == node_uuid
                            and relationship.name == relationship_name
                            and element.peer_id == peer_id_2
                            and element_prop.property_type == conflict_property_type_2
                        ):
                            assert element_prop.conflict
                            assert element_prop.conflict == EnrichedDiffConflict(
                                uuid=element_prop.conflict.uuid,
                                base_branch_action=DiffAction.UPDATED,
                                base_branch_value=base_property_value_2,
                                base_branch_changed_at=base_conflict_property_2.changed_at,
                                diff_branch_action=DiffAction.REMOVED,
                                diff_branch_value=branch_property_value_2,
                                diff_branch_changed_at=branch_conflict_property_2.changed_at,
                                selected_branch=None,
                            )
                        else:
                            assert element_prop.conflict is None

    async def test_manually_fixed_attribute_property_conflict_cleared(self, db: InfrahubDatabase) -> None:
        attribute_name = "smell"
        node_uuid = str(uuid4())
        node_kind = "SomethingSmelly"
        base_property = EnrichedPropertyFactory.build(
            property_type=DatabaseEdgeType.HAS_VALUE, action=DiffAction.UPDATED, new_value="potato salad"
        )
        base_properties = {
            base_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_SOURCE),
        }
        base_attributes = {
            EnrichedAttributeFactory.build(),
            EnrichedAttributeFactory.build(properties=base_properties, name=attribute_name),
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                attributes=base_attributes,
                relationships=set(),
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property = EnrichedPropertyFactory.build(
            property_type=DatabaseEdgeType.HAS_OWNER,
            action=DiffAction.UPDATED,
            new_value="ham sandwich",
            conflict=EnrichedConflictFactory.build(),
        )
        branch_properties = {
            branch_conflict_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        branch_attributes = {
            EnrichedAttributeFactory.build(),
            EnrichedAttributeFactory.build(properties=branch_properties, name=attribute_name),
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                attributes=branch_attributes,
                relationships=set(),
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for prop in attribute.properties:
                    assert prop.conflict is None

    async def test_unchanged_attribute_property_clears_conflict(self, db: InfrahubDatabase) -> None:
        attribute_name = "smell"
        node_uuid = str(uuid4())
        node_kind = "SomethingSmelly"
        base_property_1 = EnrichedPropertyFactory.build(
            property_type=DatabaseEdgeType.HAS_VALUE, action=DiffAction.UNCHANGED, new_value="potato salad"
        )
        base_property_2 = EnrichedPropertyFactory.build(
            property_type=DatabaseEdgeType.IS_PROTECTED, action=DiffAction.UPDATED, new_value="True"
        )
        base_properties = {
            base_property_1,
            base_property_2,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_SOURCE),
        }
        base_attributes = {
            EnrichedAttributeFactory.build(),
            EnrichedAttributeFactory.build(properties=base_properties, name=attribute_name),
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                attributes=base_attributes,
                relationships=set(),
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property = EnrichedPropertyFactory.build(
            property_type=DatabaseEdgeType.HAS_VALUE,
            action=DiffAction.UPDATED,
            new_value="ham sandwich",
            conflict=EnrichedConflictFactory.build(),
        )
        branch_conflict_property_2 = EnrichedPropertyFactory.build(
            property_type=DatabaseEdgeType.HAS_VALUE,
            action=DiffAction.UNCHANGED,
            previous_value="potato salad",
            new_value="potato salad",
            conflict=EnrichedConflictFactory.build(),
        )
        branch_properties = {
            branch_conflict_property,
            branch_conflict_property_2,
            EnrichedPropertyFactory.build(
                property_type=DatabaseEdgeType.HAS_VALUE, conflict=EnrichedConflictFactory.build()
            ),
        }
        branch_attributes = {
            EnrichedAttributeFactory.build(),
            EnrichedAttributeFactory.build(properties=branch_properties, name=attribute_name),
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                attributes=branch_attributes,
                relationships=set(),
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for prop in attribute.properties:
                    assert prop.conflict is None

    async def test_manually_fixed_cardinality_one_conflict_cleared(
        self, db: InfrahubDatabase, car_person_schema: SchemaBranch
    ) -> None:
        branch = await create_branch(db=db, branch_name="branch")
        property_type = DatabaseEdgeType.IS_RELATED
        relationship_name = "owner"
        node_uuid = str(uuid4())
        node_kind = "TestCar"
        previous_peer_id = str(uuid4())
        new_base_peer_id = str(uuid4())
        base_properties = {
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        base_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=new_base_peer_id, properties=base_properties, action=DiffAction.UPDATED
                    )
                },
                cardinality=RelationshipCardinality.ONE,
            )
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=base_relationships,
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property = EnrichedPropertyFactory.build(
            property_type=property_type,
            previous_value=previous_peer_id,
            new_value=None,
            action=DiffAction.REMOVED,
            conflict=EnrichedConflictFactory.build(),
        )
        branch_properties = {
            branch_conflict_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_OWNER),
        }
        branch_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=previous_peer_id, properties=branch_properties, action=DiffAction.REMOVED
                    )
                },
                cardinality=RelationshipCardinality.ONE,
            )
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=branch_relationships,
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes, diff_branch_name=branch.name)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for prop in attribute.properties:
                    assert prop.conflict is None
            for rel in node.relationships:
                for rel_element in rel.relationships:
                    assert rel_element.conflict is None

    @pytest.mark.parametrize(
        ("base_action", "branch_action"),
        [(DiffAction.UNCHANGED, DiffAction.ADDED), (DiffAction.REMOVED, DiffAction.UNCHANGED)],
    )
    async def test_unchanged_cardinality_one_clears_conflicts(
        self, db: InfrahubDatabase, car_person_schema: SchemaBranch, base_action: DiffAction, branch_action: DiffAction
    ) -> None:
        branch = await create_branch(db=db, branch_name="branch")
        property_type = DatabaseEdgeType.IS_RELATED
        relationship_name = "owner"
        node_uuid = str(uuid4())
        node_kind = "TestCar"
        peer_id = str(uuid4())
        base_properties = {
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
            EnrichedPropertyFactory.build(property_type=property_type, action=base_action),
        }
        base_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=peer_id, properties=base_properties, action=DiffAction.UPDATED
                    )
                },
                cardinality=RelationshipCardinality.ONE,
            )
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=base_relationships,
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property = EnrichedPropertyFactory.build(
            property_type=property_type,
            previous_value=peer_id,
            action=branch_action,
            conflict=EnrichedConflictFactory.build(),
        )
        branch_properties = {
            branch_conflict_property,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_OWNER),
        }
        branch_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(
                        peer_id=peer_id,
                        properties=branch_properties,
                        action=DiffAction.REMOVED,
                        conflict=EnrichedConflictFactory.build(),
                    )
                },
                cardinality=RelationshipCardinality.ONE,
            )
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=branch_relationships,
            ),
            EnrichedNodeFactory.build(relationships=set()),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes, diff_branch_name=branch.name)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for prop in attribute.properties:
                    assert prop.conflict is None
            for rel in node.relationships:
                for rel_element in rel.relationships:
                    assert rel_element.conflict is None
                    for prop in rel_element.properties:
                        assert prop.conflict is None

    async def test_unchanged_cardinality_many_rel_clears_conflict(
        self, db: InfrahubDatabase, car_person_schema: SchemaBranch
    ) -> None:
        branch = await create_branch(db=db, branch_name="branch")
        peer_id_1 = str(uuid4())
        peer_id_2 = str(uuid4())
        conflict_property_type_1 = DatabaseEdgeType.HAS_SOURCE
        conflict_property_type_2 = DatabaseEdgeType.HAS_OWNER
        previous_property_value_1 = str(uuid4())
        branch_property_value_1 = str(uuid4())
        previous_property_value_2 = str(uuid4())
        relationship_name = "cars"
        node_uuid = str(uuid4())
        node_kind = "TestPerson"
        base_conflict_property_1 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_1,
            previous_value=previous_property_value_1,
            new_value=previous_property_value_1,
            action=DiffAction.UNCHANGED,
        )
        base_properties_1 = {
            base_conflict_property_1,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        base_conflict_property_2 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_2,
            previous_value=previous_property_value_2,
            new_value=str(uuid4()),
            action=DiffAction.UPDATED,
            conflict=EnrichedConflictFactory.build(),
        )
        base_properties_2 = {
            base_conflict_property_2,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PROTECTED),
        }
        base_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_1, properties=base_properties_1),
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_2, properties=base_properties_2),
                },
                cardinality=RelationshipCardinality.MANY,
            )
        }
        base_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=base_relationships,
            ),
            EnrichedNodeFactory.build(),
        }
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_conflict_property_1 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_1,
            previous_value=previous_property_value_1,
            new_value=branch_property_value_1,
            action=DiffAction.UPDATED,
            conflict=EnrichedConflictFactory.build(),
        )
        branch_properties_1 = {
            branch_conflict_property_1,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.IS_PART_OF),
        }
        branch_conflict_property_2 = EnrichedPropertyFactory.build(
            property_type=conflict_property_type_2,
            previous_value=previous_property_value_2,
            new_value=previous_property_value_2,
            action=DiffAction.UNCHANGED,
        )
        branch_properties_2 = {
            branch_conflict_property_2,
            EnrichedPropertyFactory.build(property_type=DatabaseEdgeType.HAS_ATTRIBUTE),
        }
        branch_relationships = {
            EnrichedRelationshipGroupFactory.build(
                name=relationship_name,
                relationships={
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_1, properties=branch_properties_1),
                    EnrichedRelationshipElementFactory.build(peer_id=peer_id_2, properties=branch_properties_2),
                },
                cardinality=RelationshipCardinality.MANY,
            )
        }
        branch_nodes = {
            EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                relationships=branch_relationships,
            ),
            EnrichedNodeFactory.build(),
        }
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes, diff_branch_name=branch.name)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None
            for attribute in node.attributes:
                for attr_prop in attribute.properties:
                    assert attr_prop.conflict is None
            for relationship in node.relationships:
                for element in relationship.relationships:
                    assert element.conflict is None
                    for element_prop in element.properties:
                        assert element_prop.conflict is None

    @pytest.mark.parametrize(
        ("base_action", "branch_action"),
        [(DiffAction.UNCHANGED, DiffAction.UPDATED), (DiffAction.ADDED, DiffAction.UNCHANGED)],
    )
    async def test_unchanged_node_clears_conflict(
        self, db: InfrahubDatabase, base_action: DiffAction, branch_action: DiffAction
    ) -> None:
        node_uuid = str(uuid4())
        node_kind = "SomethingSmelly"
        base_node = EnrichedNodeFactory.build(uuid=node_uuid, kind=node_kind, action=base_action, relationships=set())
        base_nodes = {base_node, EnrichedNodeFactory.build(relationships=set())}
        branch_conflict_node = EnrichedNodeFactory.build(
            uuid=node_uuid,
            kind=node_kind,
            action=branch_action,
            relationships=set(),
            conflict=EnrichedConflictFactory.build(),
        )
        branch_nodes = {branch_conflict_node, EnrichedNodeFactory.build(relationships=set())}
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None

    def _build_value_conflict_roots(
        self,
        *,
        node_kind: str,
        attribute_name: str,
        base_value: str,
        branch_value: str,
    ) -> tuple[EnrichedDiffRoot, EnrichedDiffRoot, str]:
        """Two single-attribute diff roots that both UPDATE the same node's list attribute value."""
        node_uuid = str(uuid4())

        def _make_root(value: str) -> EnrichedDiffRoot:
            value_property = EnrichedPropertyFactory.build(
                property_type=DatabaseEdgeType.HAS_VALUE,
                action=DiffAction.UPDATED,
                new_value=value,
            )
            attribute = EnrichedAttributeFactory.build(
                name=attribute_name,
                action=DiffAction.UPDATED,
                properties={value_property},
            )
            node = EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind=node_kind,
                action=DiffAction.UPDATED,
                attributes={attribute},
                relationships=set(),
            )
            return EnrichedRootFactory.build(nodes={node}, base_branch_name="main", diff_branch_name="main")

        return _make_root(base_value), _make_root(branch_value), node_uuid

    @staticmethod
    def _get_value_conflict(root: EnrichedDiffRoot, node_uuid: str, attribute_name: str) -> EnrichedDiffConflict | None:
        for node in root.nodes:
            if node.uuid != node_uuid:
                continue
            for attribute in node.attributes:
                if attribute.name != attribute_name:
                    continue
                for prop in attribute.properties:
                    if prop.property_type is DatabaseEdgeType.HAS_VALUE:
                        return prop.conflict
        return None

    async def test_ordered_false_reordered_list_no_conflict(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        # SchemaAttribute.choices ships with ordered=False, so a pure reorder is not a conflict
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="SchemaAttribute",
            attribute_name="choices",
            base_value='["a", "b", "c"]',
            branch_value='["c", "a", "b"]',
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "choices") is None

    async def test_ordered_false_content_change_still_conflicts(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="SchemaAttribute",
            attribute_name="choices",
            base_value='["a", "b"]',
            branch_value='["a", "b", "c"]',
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "choices") is not None

    async def test_ordered_false_duplicate_count_still_conflicts(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        # multiset semantics: differing element multiplicity is a real change, not a reorder
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="SchemaAttribute",
            attribute_name="choices",
            base_value='["a", "a", "b"]',
            branch_value='["a", "b"]',
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "choices") is not None

    async def test_ordered_true_reordered_list_still_conflicts(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        # SchemaNode.order_by is ordered (default True), so a reorder remains a conflict
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="SchemaNode",
            attribute_name="order_by",
            base_value='["a", "b"]',
            branch_value='["b", "a"]',
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "order_by") is not None

    @staticmethod
    def _register_unordered_json_schema(schema_branch: SchemaBranch) -> None:
        """Register a node kind holding a JSON attribute with ordered=False."""
        node_schema = NodeSchema(
            name="Widget",
            namespace="Testing",
            attributes=[AttributeSchema(name="config", kind="JSON", optional=True, ordered=False)],
        )
        schema_branch.set(name="TestingWidget", schema=node_schema)

    async def test_ordered_false_json_reordered_array_no_conflict(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        self._register_unordered_json_schema(schema_branch=register_core_models_schema)
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="TestingWidget",
            attribute_name="config",
            base_value='["a", "b", "c"]',
            branch_value='["c", "a", "b"]',
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "config") is None

    async def test_ordered_false_json_nested_object_change_still_conflicts(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        # elements are compared whole: a changed value inside one nested object is a real
        # difference even when the other elements match and the order differs
        self._register_unordered_json_schema(schema_branch=register_core_models_schema)
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="TestingWidget",
            attribute_name="config",
            base_value='[{"a": 1}, {"b": 2}]',
            branch_value='[{"b": 2}, {"a": 2}]',
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "config") is not None

    async def test_ordered_false_json_dict_value_still_conflicts(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        # a top-level JSON object is not a reorderable collection, so equivalent dicts serialized
        # with different key order fall back to exact comparison and remain a conflict
        self._register_unordered_json_schema(schema_branch=register_core_models_schema)
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="TestingWidget",
            attribute_name="config",
            base_value='{"a": 1, "b": 2}',
            branch_value='{"b": 2, "a": 1}',
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "config") is not None

    @pytest.mark.parametrize(
        "node_kind",
        [
            InfrahubKind.GRAPHQLQUERY,
            InfrahubKind.TRANSFORMJINJA2,
            InfrahubKind.TRANSFORMPYTHON,
            InfrahubKind.ARTIFACTDEFINITION,
            InfrahubKind.GENERATORDEFINITION,
        ],
    )
    async def test_repository_definition_fingerprint_no_conflict(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch, node_kind: str
    ) -> None:
        # each branch imports its own commit, so the two fingerprints differ and neither one is a choice to make
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind=node_kind,
            attribute_name="fingerprint",
            base_value="fingerprint-of-the-main-commit",
            branch_value="fingerprint-of-the-branch-commit",
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "fingerprint") is None

    async def test_fingerprint_of_other_kind_still_conflicts(
        self, db: InfrahubDatabase, default_branch: Branch, register_core_models_schema: SchemaBranch
    ) -> None:
        # a schema of the user can name an attribute "fingerprint", and a person sets its value
        base_root, branch_root, node_uuid = self._build_value_conflict_roots(
            node_kind="TestingDevice",
            attribute_name="fingerprint",
            base_value="fingerprint-of-the-main-commit",
            branch_value="fingerprint-of-the-branch-commit",
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert self._get_value_conflict(branch_root, node_uuid, "fingerprint") is not None

    @staticmethod
    def _build_property_conflict_roots(
        attribute_name: str,
        property_type: DatabaseEdgeType,
        base_values: tuple[str, str],
        branch_values: tuple[str, str],
    ) -> tuple[EnrichedDiffRoot, EnrichedDiffRoot, EnrichedDiffProperty]:
        """Two diff roots that both update one property of the same attribute, from (previous, new) values."""
        node_uuid = str(uuid4())

        def _make(values: tuple[str, str]) -> tuple[EnrichedDiffRoot, EnrichedDiffProperty]:
            prop = EnrichedPropertyFactory.build(
                property_type=property_type,
                action=DiffAction.UPDATED,
                previous_value=values[0],
                new_value=values[1],
                conflict=None,
            )
            attribute = EnrichedAttributeFactory.build(
                name=attribute_name, action=DiffAction.UPDATED, properties={prop}
            )
            node = EnrichedNodeFactory.build(
                uuid=node_uuid,
                kind="SomethingSmelly",
                action=DiffAction.UPDATED,
                attributes={attribute},
                relationships=set(),
            )
            return EnrichedRootFactory.build(nodes={node}), prop

        base_root, _ = _make(base_values)
        branch_root, branch_property = _make(branch_values)
        return base_root, branch_root, branch_property

    @pytest.mark.parametrize(
        ("attribute_name", "property_type", "conflicts"),
        [
            pytest.param("smell", DatabaseEdgeType.HAS_OWNER, False, id="owner_list"),
            pytest.param(NODE_SOURCES_FIELD, DatabaseEdgeType.HAS_SOURCE, False, id="source_list"),
            pytest.param("smell", DatabaseEdgeType.HAS_VALUE, True, id="value"),
            pytest.param("smell", DatabaseEdgeType.HAS_SOURCE, False, id="sources_of_an_attribute"),
        ],
    )
    async def test_update_that_keeps_the_value_clears_the_conflict_only_for_a_list(
        self, db: InfrahubDatabase, attribute_name: str, property_type: DatabaseEdgeType, conflicts: bool
    ) -> None:
        base_root, branch_root, branch_property = self._build_property_conflict_roots(
            attribute_name=attribute_name,
            property_type=property_type,
            base_values=('["a"]', '["a"]'),
            branch_values=('["a"]', '["b"]'),
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert (branch_property.conflict is not None) is conflicts

    @pytest.mark.parametrize(
        ("branch_owners", "conflicts"),
        [pytest.param('["b"]', False, id="same_owner"), pytest.param('["c"]', True, id="other_owner")],
    )
    async def test_owner_that_an_earlier_release_stored_in_the_diff_is_an_owner_list(
        self, db: InfrahubDatabase, branch_owners: str, conflicts: bool
    ) -> None:
        # An earlier release stored the owner ID alone, not a list of owner IDs.
        base_root, branch_root, branch_property = self._build_property_conflict_roots(
            attribute_name="smell",
            property_type=DatabaseEdgeType.HAS_OWNER,
            base_values=("a", "b"),
            branch_values=('["a"]', branch_owners),
        )

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        assert (branch_property.conflict is not None) is conflicts

    async def test_manually_fixed_node_conflict_cleared(self, db: InfrahubDatabase) -> None:
        node_uuid = str(uuid4())
        node_kind = "SomethingSmelly"
        base_node = EnrichedNodeFactory.build(
            uuid=str(uuid4()), kind=node_kind, action=DiffAction.UPDATED, relationships=set()
        )
        base_nodes = {base_node, EnrichedNodeFactory.build(relationships=set())}
        branch_conflict_node = EnrichedNodeFactory.build(
            uuid=node_uuid,
            kind=node_kind,
            action=DiffAction.REMOVED,
            relationships=set(),
            conflict=EnrichedConflictFactory.build(),
        )
        branch_nodes = {branch_conflict_node, EnrichedNodeFactory.build(relationships=set())}
        base_root = EnrichedRootFactory.build(nodes=base_nodes)
        branch_root = EnrichedRootFactory.build(nodes=branch_nodes)

        await self.__call_system_under_test(db=db, base_enriched_diff=base_root, branch_enriched_diff=branch_root)

        for node in branch_root.nodes:
            assert node.conflict is None

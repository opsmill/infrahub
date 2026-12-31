import json
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from infrahub.core.constants import BranchSupportType, HashableModelState
from infrahub.core.models import HashableModelDiff, SchemaDiff
from infrahub.core.schema import (
    AttributeSchema,
    DropdownChoice,
    GenericSchema,
    MainSchemaTypes,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
    core_models,
    internal_schema,
)
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.schema.schema_element import SchemaElementType, StoredSchemaElement
from infrahub.exceptions import ValidationError
from tests.helpers.merge_recompute.dataset import PROFILE_NODE_KIND, build_profile_schema


def test_single_relationship_uniqueness_constraint(car_person_schema_root: SchemaRoot) -> None:
    """The HFID derivation must resolve a parent-only constraint without crashing."""
    car_schema = next(n for n in car_person_schema_root.nodes if n.name == "Car")
    car_schema.uniqueness_constraints = [["owner"]]
    for attribute_schema in car_schema.attributes:
        attribute_schema.unique = False

    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=car_person_schema_root)
    schema_branch.process()

    processed_car_schema = schema_branch.get(name="TestCar", duplicate=False)
    assert processed_car_schema.uniqueness_constraints == [["owner"]]
    assert processed_car_schema.human_friendly_id is None


def test_duplicate_with_own_cache_reads_its_kinds_after_the_original_cache_is_purged(
    car_person_schema_root: SchemaRoot,
) -> None:
    original = SchemaBranch(cache={}, name="main")
    original.load_schema(schema=car_person_schema_root)
    original.process()
    expected = original.get(name="TestCar", duplicate=False).model_dump()

    copy = original.duplicate_with_own_cache(name="main")
    original._cache.clear()
    copy.load_schema(
        schema=SchemaRoot(
            nodes=[{"name": "Bike", "namespace": "Test", "attributes": [{"name": "name", "kind": "Text"}]}]
        )
    )

    assert copy.get(name="TestCar", duplicate=False).model_dump() == expected
    assert original._cache == {}
    assert "TestBike" not in original.nodes


def test_purge_unused_cache_entries_keeps_only_the_node_schemas_of_the_kinds_of_the_schema(
    car_person_schema_root: SchemaRoot,
) -> None:
    original = SchemaBranch(cache={}, name="main")
    original.load_schema(schema=car_person_schema_root)
    original.process()
    other_branch = original.duplicate(name="other")
    other_branch.load_schema(
        schema=SchemaRoot(
            nodes=[{"name": "Bike", "namespace": "Test", "attributes": [{"name": "name", "kind": "Text"}]}]
        )
    )
    bike_hash = other_branch.nodes["TestBike"]
    copy = original.duplicate_with_own_cache(name="main")
    assert bike_hash in copy._cache

    copy.purge_unused_cache_entries()

    assert set(copy._cache) == {
        *copy.nodes.values(),
        *copy.generics.values(),
        *copy.profiles.values(),
        *copy.templates.values(),
    }
    assert bike_hash in original._cache
    assert {name: copy.get(name=name, duplicate=False).model_dump() for name in copy.all_names} == {
        name: original.get(name=name, duplicate=False).model_dump() for name in original.all_names
    }


def test_a_schema_is_processed_only_after_process_completes(car_person_schema_root: SchemaRoot) -> None:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(schema=car_person_schema_root)
    assert not schema.is_processed

    schema.process()

    assert schema.is_processed


def test_a_schema_is_processed_after_process_raises() -> None:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(
        schema=SchemaRoot(
            nodes=[
                {
                    "name": "Widget",
                    "namespace": "Test",
                    "attributes": [{"name": "size", "kind": "Number", "default_value": "large"}],
                }
            ]
        )
    )

    with pytest.raises(ValidationError, match=r"^TestWidget: default value large is not a valid Number at size$"):
        schema.process()

    assert schema.is_processed


@pytest.mark.parametrize("processed", [pytest.param(True, id="processed"), pytest.param(False, id="unprocessed")])
def test_a_schema_rebuilt_from_its_dict_keeps_whether_it_is_processed(
    car_person_schema_root: SchemaRoot, processed: bool
) -> None:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(schema=car_person_schema_root)
    if processed:
        schema.process()

    rebuilt = SchemaBranch.from_dict_schema_object(
        data=json.loads(json.dumps(schema.to_dict_schema_object(), default=lambda item: item.model_dump()))
    )

    assert rebuilt.is_processed is processed


def test_a_copy_of_a_schema_keeps_whether_it_is_processed(car_person_schema_root: SchemaRoot) -> None:
    unprocessed = SchemaBranch(cache={}, name="main")
    unprocessed.load_schema(schema=car_person_schema_root)
    processed = unprocessed.duplicate()
    processed.process()

    assert not unprocessed.duplicate().is_processed
    assert not unprocessed.duplicate_with_own_cache(name="main").is_processed
    assert processed.duplicate().is_processed
    assert processed.duplicate_with_own_cache(name="main").is_processed


def test_loading_a_schema_file_into_a_processed_schema_makes_it_unprocessed(
    car_person_schema_root: SchemaRoot,
) -> None:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(schema=car_person_schema_root)
    schema.process()

    schema.load_schema(
        schema=SchemaRoot(
            nodes=[{"name": "Bike", "namespace": "Test", "attributes": [{"name": "name", "kind": "Text"}]}]
        )
    )

    assert not schema.is_processed


def test_loading_an_empty_schema_file_into_a_processed_schema_makes_it_unprocessed(
    car_person_schema_root: SchemaRoot,
) -> None:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(schema=car_person_schema_root)
    schema.process()

    schema.load_schema(schema=SchemaRoot())

    assert not schema.is_processed


def test_setting_or_deleting_a_kind_keeps_a_processed_schema_processed(car_person_schema_root: SchemaRoot) -> None:
    schema = SchemaBranch(cache={}, name="main")
    schema.load_schema(schema=car_person_schema_root)
    schema.process()

    schema.set(name="TestCar", schema=schema.get(name="TestCar"))
    schema.delete(name="TestCar")

    assert schema.is_processed


def test_validate_names_rejects_double_underscore_in_attribute_name() -> None:
    schema = SchemaBranch(cache={}, name="test")
    schema.load_schema(
        schema=SchemaRoot(
            nodes=[
                NodeSchema(
                    name="Underscore",
                    namespace="Testing",
                    attributes=[
                        AttributeSchema(name="name", kind="Text"),
                        AttributeSchema(name="name__asc", kind="Text"),
                    ],
                ),
            ],
        ),
    )

    with pytest.raises(
        ValueError,
        match=r"TestingUnderscore: 'name__asc' cannot be used as an attribute name",
    ):
        schema.validate_names()


def test_validate_names_rejects_double_underscore_in_relationship_name() -> None:
    schema = SchemaBranch(cache={}, name="test")
    schema.load_schema(
        schema=SchemaRoot(
            nodes=[
                NodeSchema(
                    name="Underscore",
                    namespace="Testing",
                    attributes=[AttributeSchema(name="name", kind="Text")],
                    relationships=[
                        RelationshipSchema(name="peer__link", peer="TestingUnderscore", optional=True),
                    ],
                ),
            ],
        ),
    )

    with pytest.raises(
        ValueError,
        match=r"TestingUnderscore: 'peer__link' cannot be used as a relationship name",
    ):
        schema.validate_names()


def test_local_attribute_keeps_its_branch_support_over_the_generic() -> None:
    """An attribute redefined on a node must not pick up the branch support of the generic's own copy.

    Generics may declare an attribute that every implementer carries while the implementers scope it
    differently, so the local definition has to win outright.
    """
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(
        schema=SchemaRoot(
            generics=[
                GenericSchema(
                    name="Item",
                    namespace="Testing",
                    branch=BranchSupportType.AGNOSTIC,
                    attributes=[
                        AttributeSchema(name="name", kind="Text"),
                        AttributeSchema(name="revision", kind="Text", branch=BranchSupportType.LOCAL),
                    ],
                )
            ],
            nodes=[
                NodeSchema(
                    name="Note",
                    namespace="Testing",
                    branch=BranchSupportType.AGNOSTIC,
                    inherit_from=["TestingItem"],
                    attributes=[AttributeSchema(name="revision", kind="Text", branch=BranchSupportType.AWARE)],
                )
            ],
        )
    )
    schema_branch.process()

    generic_revision = schema_branch.get_generic(name="TestingItem", duplicate=False).get_attribute(name="revision")
    assert generic_revision.branch == BranchSupportType.LOCAL

    node_revision = schema_branch.get_node(name="TestingNote", duplicate=False).get_attribute(name="revision")
    assert node_revision.branch == BranchSupportType.AWARE
    assert node_revision.inherited is False


def _load_processed_branch(schema_root: SchemaRoot) -> SchemaBranch:
    branch = SchemaBranch(cache={}, name="test")
    branch.load_schema(schema=SchemaRoot(**internal_schema))
    branch.load_schema(schema=SchemaRoot(**core_models))
    branch.load_schema(schema=schema_root)
    branch.process()
    return branch


class TestDiffIdenticalBranches:
    """A merge candidate built from two identical processed branches must produce an empty diff.

    This mirrors how a proposed change without schema modifications assembles its candidate
    schema; any reported diff there triggers pointless constraint validation across the branch.
    """

    def test_identical_branches_diff_empty(self, car_person_schema_root: SchemaRoot) -> None:
        dest_schema = _load_processed_branch(schema_root=car_person_schema_root)
        source_schema = dest_schema.duplicate()

        candidate_schema = dest_schema.duplicate()
        candidate_schema.update(schema=source_schema)

        assert dest_schema.diff(other=candidate_schema).all == []

    def test_identical_hierarchical_branches_diff_empty(self) -> None:
        schema_root = SchemaRoot(
            generics=[
                GenericSchema(
                    name="Location",
                    namespace="Testing",
                    hierarchical=True,
                    default_filter="name__value",
                    attributes=[
                        AttributeSchema(name="name", kind="Text", unique=True),
                    ],
                ),
            ],
            nodes=[
                NodeSchema(
                    name="Country",
                    namespace="Testing",
                    inherit_from=["TestingLocation"],
                    parent="",
                    children="TestingSite",
                ),
                NodeSchema(
                    name="Site",
                    namespace="Testing",
                    inherit_from=["TestingLocation"],
                    parent="TestingCountry",
                    children="",
                ),
            ],
        )
        dest_schema = _load_processed_branch(schema_root=schema_root)
        source_schema = dest_schema.duplicate()

        candidate_schema = dest_schema.duplicate()
        candidate_schema.update(schema=source_schema)

        assert dest_schema.diff(other=candidate_schema).all == []


def _processed_car_person_branch(schema_root: SchemaRoot, with_ids: bool) -> SchemaBranch:
    if with_ids:
        for node in schema_root.nodes:
            node.id = f"{node.kind}-id"
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema_root)
    schema_branch.process()
    return schema_branch


def _with_another_car_description(schema_branch: SchemaBranch) -> SchemaBranch:
    other = schema_branch.duplicate()
    car = other.get(name="TestCar")
    car.description = "Another description"
    other.set(name="TestCar", schema=car)
    return other


MATCHED_BY_NAME_OR_ID = pytest.mark.parametrize(
    "with_ids", [pytest.param(False, id="kinds_matched_by_name"), pytest.param(True, id="kinds_matched_by_id")]
)


@MATCHED_BY_NAME_OR_ID
def test_diff_reports_only_the_kind_whose_stored_hash_differs(
    car_person_schema_root: SchemaRoot, with_ids: bool
) -> None:
    schema_branch = _processed_car_person_branch(schema_root=car_person_schema_root, with_ids=with_ids)
    other = _with_another_car_description(schema_branch=schema_branch)
    assert other.nodes["TestPerson"] == schema_branch.nodes["TestPerson"]
    assert other.nodes["TestCar"] != schema_branch.nodes["TestCar"]

    schema_diff = schema_branch.diff(other=other)

    assert schema_diff == SchemaDiff(changed={"TestCar": HashableModelDiff(changed={"description": None})})


@MATCHED_BY_NAME_OR_ID
def test_diff_compares_only_the_kinds_stored_under_different_hashes(
    car_person_schema_root: SchemaRoot, with_ids: bool
) -> None:
    compared_kinds: list[str] = []

    class ComparisonRecordingNodeSchema(NodeSchema):
        """Records its kind each time a comparison of two nodes reads the fields it compares."""

        def _get_field_names_for_diff(self) -> list[str]:
            compared_kinds.append(self.kind)
            return super()._get_field_names_for_diff()

    schema_branch = _processed_car_person_branch(schema_root=car_person_schema_root, with_ids=with_ids)
    # Only one side holds recording nodes, so each comparison is recorded once.
    recording_branch = SchemaBranch(cache={}, name="test")
    for kind in schema_branch.all_names:
        stored = schema_branch.get(name=kind, duplicate=False)
        if kind in {"TestCar", "TestPerson"}:
            stored = ComparisonRecordingNodeSchema.model_validate(stored.model_dump())
        recording_branch.set(name=kind, schema=stored)
    other = _with_another_car_description(schema_branch=recording_branch)

    schema_branch.diff(other=other)

    assert compared_kinds == ["TestCar"]


def test_diff_reports_a_kind_absent_on_both_sides_as_removed(car_person_schema_root: SchemaRoot) -> None:
    schema_branch = _processed_car_person_branch(schema_root=car_person_schema_root, with_ids=True)
    car = schema_branch.get(name="TestCar")
    car.state = HashableModelState.ABSENT
    schema_branch.set(name="TestCar", schema=car)
    other = schema_branch.duplicate()

    schema_diff = schema_branch.diff(other=other)

    assert schema_diff.removed == {"TestCar": None}
    assert schema_diff.changed == {}
    assert schema_diff.added == {}


class TestDeleteRemovesGeneratedKinds:
    """The profile and template generated from a kind must not outlive it in the schema maps.

    Between the delete and the next process() any reader would otherwise see a generated kind
    whose backing schema is gone, and reprocessing has to land on the schema that never held it.
    """

    @staticmethod
    def _gadget_and_widget_schema(with_gadget: bool) -> SchemaRoot:
        nodes = [
            NodeSchema(
                name="Widget",
                namespace="Testing",
                attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
            ),
        ]
        if with_gadget:
            nodes.append(
                NodeSchema(
                    name="Gadget",
                    namespace="Testing",
                    generate_template=True,
                    attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
                )
            )
        return SchemaRoot(nodes=nodes)

    def test_reprocessing_after_delete_matches_schema_without_the_node(self) -> None:
        baseline = _load_processed_branch(schema_root=self._gadget_and_widget_schema(with_gadget=False))
        branch = _load_processed_branch(schema_root=self._gadget_and_widget_schema(with_gadget=True))

        branch.delete(name="TestingGadget")
        branch.process()

        assert branch.get_hash() == baseline.get_hash()
        assert sorted(branch.node_names) == sorted(baseline.node_names)
        assert sorted(branch.generic_names) == sorted(baseline.generic_names)
        assert sorted(branch.profile_names) == sorted(baseline.profile_names)
        assert sorted(branch.template_names) == sorted(baseline.template_names)

        hash_after_removal = branch.get_hash()
        branch.process()

        assert branch.get_hash() == hash_after_removal

    def test_delete_node_removes_its_template_and_profile(self) -> None:
        branch = _load_processed_branch(schema_root=self._gadget_and_widget_schema(with_gadget=True))
        assert "TemplateTestingGadget" in branch.template_names
        assert "ProfileTestingGadget" in branch.profile_names

        branch.delete(name="TestingGadget")

        assert "TemplateTestingGadget" not in branch.template_names
        assert "ProfileTestingGadget" not in branch.profile_names

    def test_delete_generic_removes_its_template(self) -> None:
        schema_root = SchemaRoot(
            generics=[
                GenericSchema(
                    name="Part",
                    namespace="Testing",
                    attributes=[AttributeSchema(name="name", kind="Text")],
                ),
            ],
            nodes=[
                NodeSchema(
                    name="Gadget",
                    namespace="Testing",
                    generate_template=True,
                    inherit_from=["TestingPart"],
                    attributes=[
                        AttributeSchema(name="name", kind="Text", unique=True),
                    ],
                ),
            ],
        )
        branch = _load_processed_branch(schema_root=schema_root)
        assert "TemplateTestingPart" in branch.generic_names

        branch.delete(name="TestingPart")

        assert "TemplateTestingPart" not in branch.generic_names


class TestProcessWithOrphanedTemplate:
    """A schema holding a generated template whose backing node is gone must reprocess cleanly.

    A registry can hold such an orphan when the node was removed without cleaning up the
    kinds generated from it; reprocessing must drop the orphan instead of failing.
    """

    def test_process_removes_orphaned_template_and_profile(self) -> None:
        schema_root = SchemaRoot(
            nodes=[
                NodeSchema(
                    name="Gadget",
                    namespace="Testing",
                    generate_template=True,
                    attributes=[
                        AttributeSchema(name="name", kind="Text", unique=True),
                    ],
                ),
            ],
        )
        branch = _load_processed_branch(schema_root=schema_root)
        assert "TemplateTestingGadget" in branch.template_names
        assert "ProfileTestingGadget" in branch.profile_names

        # Drop the node from the map directly, bypassing the delete() cascade, to mirror
        # a registry that already holds an orphaned template
        del branch.nodes["TestingGadget"]

        branch.process()

        assert "TemplateTestingGadget" not in branch.template_names
        assert "ProfileTestingGadget" not in branch.profile_names


class TestHierarchySchemaProcessingSetsCorrectPeerAndHierarchical:
    """Proves that schema processing produces the peer/hierarchical values in an expected manner."""

    @pytest.fixture(scope="class")
    def processed_schema(self) -> SchemaBranch:
        schema_root = SchemaRoot(
            generics=[
                GenericSchema(
                    name="Location",
                    namespace="Testing",
                    hierarchical=True,
                    default_filter="name__value",
                    attributes=[
                        AttributeSchema(name="name", kind="Text", unique=True),
                    ],
                ),
            ],
            nodes=[
                NodeSchema(
                    name="Country",
                    namespace="Testing",
                    inherit_from=["TestingLocation"],
                    parent="",
                    children="TestingSite",
                ),
                NodeSchema(
                    name="Site",
                    namespace="Testing",
                    inherit_from=["TestingLocation"],
                    parent="TestingCountry",
                    children="",
                ),
            ],
        )
        branch = SchemaBranch(cache={}, name="test")
        branch.load_schema(schema=schema_root)
        branch.process_inheritance()
        branch.process_hierarchy()
        branch.add_hierarchy_generic()
        branch.add_hierarchy_node()
        return branch

    def test_concrete_node_parent_has_peer_different_from_hierarchical(self, processed_schema: SchemaBranch) -> None:
        """On a concrete node, parent.peer is the concrete parent kind while hierarchical is the generic."""
        site = processed_schema.get("TestingSite", duplicate=False)
        parent_rel = site.get_relationship(name="parent")

        assert parent_rel.peer == "TestingCountry"
        assert parent_rel.hierarchical == "TestingLocation"
        assert parent_rel.peer != parent_rel.hierarchical

    def test_generic_parent_has_peer_equal_to_hierarchical(self, processed_schema: SchemaBranch) -> None:
        """On the generic itself, parent.peer and hierarchical are both the generic kind."""
        generic = processed_schema.get("TestingLocation", duplicate=False)
        parent_rel = generic.get_relationship(name="parent")

        assert parent_rel.peer == "TestingLocation"
        assert parent_rel.hierarchical == "TestingLocation"
        assert parent_rel.peer == parent_rel.hierarchical


def _location_generic() -> GenericSchema:
    return GenericSchema(
        name="Location",
        namespace="Testing",
        hierarchical=True,
        default_filter="name__value",
        attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    )


def _location_node(name: str, parent: str, children: str = "", inherit_from: list[str] | None = None) -> NodeSchema:
    return NodeSchema(
        name=name,
        namespace="Testing",
        inherit_from=inherit_from or ["TestingLocation"],
        parent=parent,
        children=children,
    )


def _non_hierarchical_building_generic() -> GenericSchema:
    return GenericSchema(
        name="BuildingGeneric",
        namespace="Testing",
        default_filter="name__value",
        attributes=[AttributeSchema(name="name", kind="Text", unique=True)],
    )


def _building_with_racks() -> NodeSchema:
    return _location_node(
        name="Building",
        parent="",
        children="TestingRack",
        inherit_from=["TestingLocation", "TestingBuildingGeneric"],
    )


@dataclass
class HierarchyParentCase:
    name: str
    stages: list[SchemaRoot]
    """Each stage is loaded on a copy of the branch processed after the previous stage."""
    kind: str


HIERARCHY_MANDATORY_PARENT_CASES = [
    HierarchyParentCase(
        name="parent_is_a_non_hierarchical_generic",
        stages=[
            SchemaRoot(
                generics=[_location_generic(), _non_hierarchical_building_generic()],
                nodes=[_building_with_racks(), _location_node(name="Rack", parent="TestingBuildingGeneric")],
            )
        ],
        kind="TestingRack",
    ),
    HierarchyParentCase(
        name="hierarchical_generic_stored_before_its_nodes",
        stages=[
            SchemaRoot(generics=[_location_generic()]),
            SchemaRoot(
                nodes=[
                    _location_node(name="Country", parent="", children="TestingState"),
                    _location_node(name="State", parent="TestingCountry"),
                ]
            ),
        ],
        kind="TestingState",
    ),
    HierarchyParentCase(
        name="parent_changed_on_an_existing_node",
        stages=[
            SchemaRoot(
                generics=[_location_generic()],
                nodes=[
                    _location_node(name="Country", parent=""),
                    _location_node(name="State", parent=""),
                ],
            ),
            SchemaRoot(
                nodes=[
                    _location_node(name="Country", parent="", children="TestingState"),
                    _location_node(name="State", parent="TestingCountry"),
                ]
            ),
        ],
        kind="TestingState",
    ),
]


def _process_stages(stages: list[SchemaRoot]) -> SchemaBranch:
    branch = SchemaBranch(cache={}, name="test")
    branch.load_schema(schema=SchemaRoot(**internal_schema))
    branch.load_schema(schema=SchemaRoot(**core_models))
    for index, stage in enumerate(stages):
        if index:
            branch = branch.duplicate()
        branch.load_schema(schema=stage)
        branch.process()
    return branch


HIERARCHY_OPTIONAL_PARENT_CASES = [
    HierarchyParentCase(
        name="root_node",
        stages=[
            SchemaRoot(
                generics=[_location_generic()],
                nodes=[
                    _location_node(name="Country", parent="", children="TestingState"),
                    _location_node(name="State", parent="TestingCountry"),
                ],
            )
        ],
        kind="TestingCountry",
    ),
    HierarchyParentCase(
        name="parent_is_its_own_kind",
        stages=[
            SchemaRoot(
                generics=[_location_generic()],
                nodes=[_location_node(name="Area", parent="TestingArea", children="TestingArea")],
            )
        ],
        kind="TestingArea",
    ),
    HierarchyParentCase(
        name="parent_is_a_non_hierarchical_generic_it_inherits",
        stages=[
            SchemaRoot(
                generics=[_location_generic(), _non_hierarchical_building_generic()],
                nodes=[
                    _location_node(
                        name="Building",
                        parent="TestingBuildingGeneric",
                        children="TestingBuilding",
                        inherit_from=["TestingLocation", "TestingBuildingGeneric"],
                    ),
                ],
            )
        ],
        kind="TestingBuilding",
    ),
    HierarchyParentCase(
        name="parent_changed_to_the_top_of_the_tree",
        stages=[
            SchemaRoot(
                generics=[_location_generic()],
                nodes=[
                    _location_node(name="Country", parent="", children="TestingState"),
                    _location_node(name="State", parent="TestingCountry"),
                ],
            ),
            SchemaRoot(
                nodes=[
                    _location_node(name="Country", parent=""),
                    _location_node(name="State", parent=""),
                ]
            ),
        ],
        kind="TestingState",
    ),
]


class TestHierarchyParentIsMandatoryOrOptional:
    @pytest.mark.parametrize("case", [pytest.param(c, id=c.name) for c in HIERARCHY_MANDATORY_PARENT_CASES])
    def test_parent_is_mandatory(self, case: HierarchyParentCase) -> None:
        branch = _process_stages(stages=case.stages)

        parent_rel = branch.get_node(name=case.kind, duplicate=False).get_relationship(name="parent")

        assert (parent_rel.optional, parent_rel.min_count) == (False, 1)

    @pytest.mark.parametrize(
        "constraint",
        [
            pytest.param({"uniqueness_constraints": [["parent", "name__value"]]}, id="uniqueness_constraints"),
            pytest.param({"human_friendly_id": ["parent__name__value", "name__value"]}, id="human_friendly_id"),
        ],
    )
    def test_parent_of_a_node_under_a_non_hierarchical_generic_can_be_used_in_a_constraint(
        self, constraint: dict[str, list[list[str]] | list[str]]
    ) -> None:
        rack = _location_node(name="Rack", parent="TestingBuildingGeneric").model_copy(update=constraint)
        stage = SchemaRoot(
            generics=[_location_generic(), _non_hierarchical_building_generic()],
            nodes=[_building_with_racks(), rack],
        )

        branch = _process_stages(stages=[stage])

        parent_rel = branch.get_node(name="TestingRack", duplicate=False).get_relationship(name="parent")
        assert (parent_rel.optional, parent_rel.min_count) == (False, 1)

    @pytest.mark.parametrize("case", [pytest.param(c, id=c.name) for c in HIERARCHY_OPTIONAL_PARENT_CASES])
    def test_parent_is_optional(self, case: HierarchyParentCase) -> None:
        branch = _process_stages(stages=case.stages)

        parent_rel = branch.get_node(name=case.kind, duplicate=False).get_relationship(name="parent")

        assert (parent_rel.optional, parent_rel.min_count) == (True, 0)


def _processed_profile_schema_branch(cross_relationship_hfid: bool) -> SchemaBranch:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=build_profile_schema(cross_relationship_hfid=cross_relationship_hfid))
    schema_branch.process()
    return schema_branch


def test_object_kinds_different_from_another_schema_branch() -> None:
    reference = _processed_profile_schema_branch(cross_relationship_hfid=False)
    changed = _processed_profile_schema_branch(cross_relationship_hfid=True)

    assert changed.get_object_kinds_different_from(reference) == [f"Profile{PROFILE_NODE_KIND}", PROFILE_NODE_KIND]
    assert (
        reference.get_object_kinds_different_from(_processed_profile_schema_branch(cross_relationship_hfid=False)) == []
    )


@pytest.mark.parametrize(
    ("uniqueness_constraints", "expected"),
    [
        pytest.param([["name__value", "owner"]], [["name__value", "owner"]], id="same_fields_reordered"),
        pytest.param([["name__value"]], [["name__value"], ["owner", "name__value"]], id="subset"),
        pytest.param(
            [["name__value", "owner", "color__value"]],
            [["name__value", "owner", "color__value"], ["owner", "name__value"]],
            id="superset",
        ),
    ],
)
def test_hfid_constraint_matches_existing_constraint_by_field_set(
    car_person_schema_root: SchemaRoot, uniqueness_constraints: list[list[str]], expected: list[list[str]]
) -> None:
    """A constraint with the HFID's fields in another order counts as the HFID constraint."""
    car_schema = next(n for n in car_person_schema_root.nodes if n.name == "Car")
    car_schema.human_friendly_id = ["owner__name__value", "name__value"]
    car_schema.uniqueness_constraints = uniqueness_constraints
    for attribute_schema in car_schema.attributes:
        attribute_schema.unique = False

    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=car_person_schema_root)
    schema_branch.process()

    assert schema_branch.get(name="TestCar", duplicate=False).uniqueness_constraints == expected


class StoreRecordingCache(dict[str, MainSchemaTypes]):  # noqa: FURB189 - a schema branch takes its cache as a dict
    """Schema cache that records the hash of every schema stored in it, also when the hash is already cached."""

    def __init__(self) -> None:
        super().__init__()
        self.stored_hashes: list[str] = []

    def __contains__(self, key: object) -> bool:
        # A schema branch looks up the hash of every schema it stores before adding it.
        self.stored_hashes.append(str(key))
        return super().__contains__(key)

    @property
    def stored_kinds(self) -> list[str]:
        return [self[schema_hash].kind for schema_hash in self.stored_hashes]


def test_hfid_constraint_step_stores_only_the_nodes_it_adds_the_constraint_to(
    car_person_schema_root: SchemaRoot,
) -> None:
    cache = StoreRecordingCache()
    schema_branch = SchemaBranch(cache=cache, name="test")
    schema_branch.load_schema(schema=car_person_schema_root)
    schema_branch.process()
    person = schema_branch.get(name="TestPerson")
    person.uniqueness_constraints = None
    schema_branch.set(name="TestPerson", schema=person)
    cache.stored_hashes.clear()

    schema_branch.process_human_friendly_id()

    assert cache.stored_kinds == ["TestPerson"]
    assert schema_branch.get(name="TestPerson", duplicate=False).uniqueness_constraints == [["name__value"]]
    assert schema_branch.get(name="TestCar", duplicate=False).uniqueness_constraints == [["name__value"]]


def _labelled_device_schema(
    node_attributes: list[AttributeSchema], node_constraints: list[list[str]] | None = None
) -> SchemaRoot:
    return SchemaRoot(
        generics=[
            GenericSchema(
                name="Labelled",
                namespace="Testing",
                attributes=[
                    AttributeSchema(name="name", kind="Text", unique=True),
                    AttributeSchema(name="serial", kind="Text", optional=True),
                ],
            )
        ],
        nodes=[
            NodeSchema(
                name="Device",
                namespace="Testing",
                inherit_from=["TestingLabelled"],
                attributes=node_attributes,
                uniqueness_constraints=node_constraints,
            )
        ],
    )


@dataclass
class UniquenessSyncTestCase:
    name: str
    node_attributes: list[AttributeSchema]
    node_constraints: list[list[str]] | None
    expected_unique_attributes: list[str]
    expected_constraints: list[list[str]]


@pytest.mark.parametrize(
    "test_case",
    [
        UniquenessSyncTestCase(
            name="inherited_unique_attribute_in_inherited_constraint",
            node_attributes=[],
            node_constraints=None,
            expected_unique_attributes=["name"],
            expected_constraints=[["name__value"]],
        ),
        UniquenessSyncTestCase(
            name="inherited_attribute_made_unique_by_a_node_constraint",
            node_attributes=[],
            node_constraints=[["serial__value"]],
            expected_unique_attributes=["name", "serial"],
            expected_constraints=[["serial__value"], ["name__value"]],
        ),
        UniquenessSyncTestCase(
            name="local_unique_attribute_added_to_the_constraints",
            node_attributes=[AttributeSchema(name="asset_tag", kind="Text", unique=True)],
            node_constraints=None,
            expected_unique_attributes=["asset_tag", "name"],
            expected_constraints=[["name__value"], ["asset_tag__value"]],
        ),
        UniquenessSyncTestCase(
            name="local_attribute_made_unique_by_a_node_constraint",
            node_attributes=[AttributeSchema(name="asset_tag", kind="Text")],
            node_constraints=[["asset_tag__value"]],
            expected_unique_attributes=["asset_tag", "name"],
            expected_constraints=[["asset_tag__value"], ["name__value"]],
        ),
    ],
    ids=lambda test_case: test_case.name,
)
def test_uniqueness_sync_of_a_node_that_inherits_a_unique_attribute(test_case: UniquenessSyncTestCase) -> None:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(
        schema=_labelled_device_schema(
            node_attributes=test_case.node_attributes, node_constraints=test_case.node_constraints
        )
    )
    schema_branch.process()

    device = schema_branch.get(name="TestingDevice", duplicate=False)
    assert sorted(attribute.name for attribute in device.unique_attributes) == test_case.expected_unique_attributes
    assert device.uniqueness_constraints == test_case.expected_constraints


def test_uniqueness_sync_stores_nothing_on_a_processed_node_that_inherits_a_unique_attribute() -> None:
    cache = StoreRecordingCache()
    schema_branch = SchemaBranch(cache=cache, name="test")
    schema_branch.load_schema(schema=_labelled_device_schema(node_attributes=[]))
    schema_branch.process()
    device = schema_branch.get(name="TestingDevice", duplicate=False)
    assert device.get_attribute(name="name").inherited is True
    assert device.uniqueness_constraints == [["name__value"]]
    cache.stored_hashes.clear()

    schema_branch.sync_uniqueness_constraints_and_unique_attributes()

    assert cache.stored_kinds == []


def _twice_processed_device_branch(cache: dict[str, MainSchemaTypes]) -> SchemaBranch:
    schema_branch = SchemaBranch(cache=cache, name="test")
    schema_branch.load_schema(schema=_labelled_device_schema(node_attributes=[]))
    schema_branch.process()
    schema_branch.process()
    return schema_branch


def test_inheritance_stores_nothing_on_a_processed_schema() -> None:
    cache = StoreRecordingCache()
    schema_branch = _twice_processed_device_branch(cache=cache)
    cache.stored_hashes.clear()

    schema_branch.process_inheritance()

    # Profiles are not among the nodes, so the step empties the list of profiles that the profile step put on CoreProfile.
    assert cache.stored_kinds == ["CoreProfile"]
    assert schema_branch.get_generic(name="TestingLabelled", duplicate=False).used_by == ["TestingDevice"]


def test_inheritance_stores_nothing_on_a_duplicate_of_a_processed_schema() -> None:
    cache = StoreRecordingCache()
    copy = _twice_processed_device_branch(cache=cache).duplicate()
    cache.stored_hashes.clear()

    copy.process_inheritance()

    assert cache.stored_kinds == ["CoreProfile"]


def test_inheritance_updates_an_inherited_attribute_after_the_generic_changes() -> None:
    schema_branch = _twice_processed_device_branch(cache={}).duplicate()
    generic = schema_branch.get_generic(name="TestingLabelled")
    generic.get_attribute(name="serial").description = "Serial number"
    schema_branch.set(name="TestingLabelled", schema=generic)

    schema_branch.process()

    device = schema_branch.get_node(name="TestingDevice", duplicate=False)
    assert device.get_attribute(name="serial").description == "Serial number"


def test_inheritance_adds_an_attribute_added_to_the_generic() -> None:
    schema_branch = _twice_processed_device_branch(cache={}).duplicate()
    generic = schema_branch.get_generic(name="TestingLabelled")
    generic.attributes.append(AttributeSchema(name="vendor", kind="Text", optional=True))
    schema_branch.set(name="TestingLabelled", schema=generic)

    schema_branch.process()

    device = schema_branch.get_node(name="TestingDevice", duplicate=False)
    assert device.get_attribute(name="vendor").inherited is True


def test_inheritance_rejects_a_node_attribute_of_another_kind_than_the_changed_generic() -> None:
    schema_branch = _twice_processed_device_branch(cache={}).duplicate()
    device = schema_branch.get_node(name="TestingDevice")
    device.attributes.append(AttributeSchema(name="vendor", kind="Text", optional=True))
    schema_branch.set(name="TestingDevice", schema=device)
    schema_branch.process()
    generic = schema_branch.get_generic(name="TestingLabelled")
    generic.attributes.append(AttributeSchema(name="vendor", kind="Number", optional=True))
    schema_branch.set(name="TestingLabelled", schema=generic)

    with pytest.raises(
        ValueError,
        match=r'^TestingDevice\.vendor inherited from TestingLabelled must be the same kind \["Number", "Text"\]$',
    ):
        schema_branch.process_inheritance()


def test_inheritance_lists_a_node_added_on_a_duplicate_in_the_generic_used_by() -> None:
    schema_branch = _twice_processed_device_branch(cache={}).duplicate()
    schema_branch.load_schema(
        schema=SchemaRoot(nodes=[NodeSchema(name="Sensor", namespace="Testing", inherit_from=["TestingLabelled"])])
    )

    schema_branch.process()

    assert schema_branch.get_generic(name="TestingLabelled", duplicate=False).used_by == [
        "TestingDevice",
        "TestingSensor",
    ]
    assert schema_branch.get_node(name="TestingSensor", duplicate=False).get_attribute(name="name").inherited is True


def _stored_labelled_device_branch() -> SchemaBranch:
    schema_root = _labelled_device_schema(node_attributes=[])
    schema_root.generate_uuid()
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema_root)
    schema_branch.process()
    return schema_branch.duplicate()


def _set_absent(schema_branch: SchemaBranch, kind: str) -> None:
    schema = schema_branch.get(name=kind)
    schema.state = HashableModelState.ABSENT
    schema_branch.set(name=kind, schema=schema)


def test_processing_refuses_a_removed_generic_that_a_node_still_inherits_from() -> None:
    schema_branch = _stored_labelled_device_branch()
    _set_absent(schema_branch=schema_branch, kind="TestingLabelled")

    with pytest.raises(
        ValueError,
        match=r"^'TestingLabelled' has been removed but is still referenced in 'TestingDevice\.inherit_from'; keep it or "
        r"remove the inherit_from reference$",
    ):
        schema_branch.process()


def _stop_inheriting(schema_branch: SchemaBranch) -> None:
    device = schema_branch.get_node(name="TestingDevice")
    device.inherit_from = []
    schema_branch.set(name="TestingDevice", schema=device)


def _remove_device(schema_branch: SchemaBranch) -> None:
    _set_absent(schema_branch=schema_branch, kind="TestingDevice")


@dataclass
class RemovedGenericTestCase:
    name: str
    change_device: Callable[[SchemaBranch], None]
    device_inherit_from: list[str]


REMOVED_GENERIC_TEST_CASES: list[RemovedGenericTestCase] = [
    RemovedGenericTestCase(
        name="the_node_no_longer_inherits_from_it", change_device=_stop_inheriting, device_inherit_from=[]
    ),
    RemovedGenericTestCase(
        name="the_node_is_removed_too", change_device=_remove_device, device_inherit_from=["TestingLabelled"]
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REMOVED_GENERIC_TEST_CASES])
def test_processing_accepts_a_removed_generic_that_no_present_node_inherits_from(
    test_case: RemovedGenericTestCase,
) -> None:
    schema_branch = _stored_labelled_device_branch()
    _set_absent(schema_branch=schema_branch, kind="TestingLabelled")
    test_case.change_device(schema_branch)

    schema_branch.process()

    assert schema_branch.get(name="TestingLabelled", duplicate=False).state == HashableModelState.ABSENT
    assert schema_branch.get_node(name="TestingDevice", duplicate=False).inherit_from == test_case.device_inherit_from


def test_rejects_malformed_existing_constraint_with_corrected_hfid(car_person_schema_root: SchemaRoot) -> None:
    schema_branch = _load_processed_branch(schema_root=car_person_schema_root)
    node = schema_branch.get(name="TestCar", duplicate=False)
    node.human_friendly_id = ["name__value", "color__value"]
    node.uniqueness_constraints = [["name__value__color__value"]]

    with pytest.raises(
        ValueError,
        match=r"^TestCar: Requested unique constraint not found within node\. \(`name__value__color__value`\)$",
    ):
        schema_branch.process()


def test_malformed_hfid_is_not_propagated_to_constraints(car_person_schema_root: SchemaRoot) -> None:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=car_person_schema_root)
    node = schema_branch.get(name="TestCar", duplicate=False)
    node.human_friendly_id = ["name__value__color__value"]
    node.uniqueness_constraints = []

    schema_branch.process_human_friendly_id(raise_parsing_errors=False)

    assert schema_branch.get(name="TestCar").uniqueness_constraints == []
    with pytest.raises(
        ValueError,
        match=r"^TestCar\.human_friendly_id: name__value__color__value has too many segments on schema TestCar$",
    ):
        schema_branch.validate_human_friendly_id()


def _widget_schema(choices: list[DropdownChoice], unique_name: bool = False) -> SchemaRoot:
    return SchemaRoot(
        nodes=[
            NodeSchema(
                name="Widget",
                namespace="Testing",
                attributes=[
                    AttributeSchema(name="name", kind="Text", unique=unique_name),
                    AttributeSchema(name="status", kind="Dropdown", choices=choices),
                ],
            )
        ]
    )


def _processed_status_choices() -> list[DropdownChoice]:
    return [
        DropdownChoice(name="planned", color="#ed6a5a", label="Planned", description=""),
        DropdownChoice(name="decom", color="#f4f1bb", label="Decom", description=""),
        DropdownChoice(name="active", color="#9bc1bc", label="Active", description=""),
    ]


@dataclass
class DropdownChoicesTestCase:
    name: str
    loaded_choices: list[dict[str, str]]
    """Built into new choice objects for each use, so the expected values never share an object with the schema."""


DROPDOWN_CHOICES_TEST_CASES: list[DropdownChoicesTestCase] = [
    DropdownChoicesTestCase(
        name="unsorted_choices_without_colors",
        loaded_choices=[{"name": "active"}, {"name": "planned"}, {"name": "decom"}],
    ),
    DropdownChoicesTestCase(
        name="sorted_choices_without_colors",
        loaded_choices=[{"name": "planned"}, {"name": "decom"}, {"name": "active"}],
    ),
    DropdownChoicesTestCase(
        name="unsorted_choices_with_every_value_set",
        loaded_choices=[
            {"name": "active", "color": "#9bc1bc", "label": "Active", "description": ""},
            {"name": "planned", "color": "#ed6a5a", "label": "Planned", "description": ""},
            {"name": "decom", "color": "#f4f1bb", "label": "Decom", "description": ""},
        ],
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in DROPDOWN_CHOICES_TEST_CASES])
def test_dropdown_processing_stores_a_processed_copy_of_the_node(test_case: DropdownChoicesTestCase) -> None:
    """Processing sorts the choices and fills in their values on a copy, and leaves the node stored before as loaded."""
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(
        schema=_widget_schema(choices=[DropdownChoice(**choice) for choice in test_case.loaded_choices])
    )
    node_stored_before = schema_branch.get(name="TestingWidget", duplicate=False)

    schema_branch.process_dropdowns()

    stored_node = schema_branch.get(name="TestingWidget", duplicate=False)
    assert stored_node.get_attribute(name="status").choices == _processed_status_choices()
    assert schema_branch.nodes["TestingWidget"] == stored_node.get_hash()
    assert node_stored_before.get_attribute(name="status").choices == [
        DropdownChoice(**choice) for choice in test_case.loaded_choices
    ]


@pytest.mark.parametrize(
    "unique_name",
    [pytest.param(False, id="without_human_friendly_id"), pytest.param(True, id="with_human_friendly_id")],
)
def test_processing_an_added_dropdown_choice_stores_the_hash_of_the_processed_node(unique_name: bool) -> None:
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=_widget_schema(choices=[DropdownChoice(name="active")], unique_name=unique_name))
    schema_branch.process()

    schema_branch.load_schema(schema=_widget_schema(choices=[DropdownChoice(name="planned")], unique_name=unique_name))
    schema_branch.process()

    stored_node = schema_branch.get(name="TestingWidget", duplicate=False)
    assert stored_node.get_attribute(name="status").choices == [
        DropdownChoice(name="planned", color="#f4f1bb", label="Planned", description=""),
        DropdownChoice(name="active", color="#ed6a5a", label="Active", description=""),
    ]
    assert schema_branch.nodes["TestingWidget"] == stored_node.get_hash()


def test_dropdown_processing_replaces_a_cached_node_that_holds_the_same_choices_in_another_order() -> None:
    cache: dict[str, MainSchemaTypes] = {}
    other_branch = SchemaBranch(cache=cache, name="other")
    other_branch.load_schema(schema=_widget_schema(choices=list(reversed(_processed_status_choices()))))
    schema_branch = SchemaBranch(cache=cache, name="test")
    schema_branch.load_schema(
        schema=_widget_schema(
            choices=[DropdownChoice(name="active"), DropdownChoice(name="planned"), DropdownChoice(name="decom")]
        )
    )

    schema_branch.process_dropdowns()

    assert schema_branch.nodes["TestingWidget"] == other_branch.nodes["TestingWidget"]
    stored_node = schema_branch.get(name="TestingWidget", duplicate=False)
    assert stored_node.get_attribute(name="status").choices == _processed_status_choices()


def test_dropdown_processing_keeps_a_cached_node_that_differs_in_more_than_the_choice_order() -> None:
    cache: dict[str, MainSchemaTypes] = {}
    other_branch = SchemaBranch(cache=cache, name="other")
    other_schema = _widget_schema(choices=_processed_status_choices())
    other_schema.nodes[0].human_friendly_id = ["status__value", "name__value"]
    other_branch.load_schema(schema=other_schema)
    other_node = other_branch.get(name="TestingWidget", duplicate=False)
    schema_branch = SchemaBranch(cache=cache, name="test")
    schema = _widget_schema(
        choices=[DropdownChoice(name="active"), DropdownChoice(name="planned"), DropdownChoice(name="decom")]
    )
    schema.nodes[0].human_friendly_id = ["name__value", "status__value"]
    schema_branch.load_schema(schema=schema)

    schema_branch.process_dropdowns()

    assert schema_branch.nodes["TestingWidget"] == other_branch.nodes["TestingWidget"]
    assert other_branch.get(name="TestingWidget", duplicate=False) is other_node


class TestGetSchemaElementIds:
    def test_lists_ids_of_nodes_generics_and_their_own_fields(self) -> None:
        schema_branch = SchemaBranch(cache={}, name="test")
        schema_branch.load_schema(
            schema=SchemaRoot(
                generics=[
                    GenericSchema(
                        id="g1",
                        name="Thing",
                        namespace="Testing",
                        attributes=[AttributeSchema(id="g1a", name="label", kind="Text")],
                    )
                ],
                nodes=[
                    NodeSchema(
                        id="n1",
                        name="Widget",
                        namespace="Testing",
                        inherit_from=["TestingThing"],
                        attributes=[AttributeSchema(id="n1a", name="serial", kind="Text")],
                        relationships=[
                            RelationshipSchema(id="n1r", name="parts", peer="TestingWidget", cardinality="many")
                        ],
                    )
                ],
            )
        )
        schema_branch.process()

        assert schema_branch.get_schema_element_ids() == {
            "g1": StoredSchemaElement(element_type=SchemaElementType.GENERIC, kind="TestingThing"),
            "g1a": StoredSchemaElement(
                element_type=SchemaElementType.ATTRIBUTE, kind="TestingThing", field_name="label"
            ),
            "n1": StoredSchemaElement(element_type=SchemaElementType.NODE, kind="TestingWidget"),
            "n1a": StoredSchemaElement(
                element_type=SchemaElementType.ATTRIBUTE, kind="TestingWidget", field_name="serial"
            ),
            "n1r": StoredSchemaElement(
                element_type=SchemaElementType.RELATIONSHIP, kind="TestingWidget", field_name="parts"
            ),
        }

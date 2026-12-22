import pytest

from infrahub.core.constants import BranchSupportType
from infrahub.core.schema import (
    AttributeSchema,
    GenericSchema,
    NodeSchema,
    RelationshipSchema,
    SchemaRoot,
    core_models,
    internal_schema,
)
from infrahub.core.schema.schema_branch import SchemaBranch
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


@pytest.mark.parametrize("constraint_path", ["address__ip", "address__version"])
def test_uniqueness_constraints_rejects_non_value_attribute_property(constraint_path: str) -> None:
    schema_root = SchemaRoot(
        nodes=[
            NodeSchema(
                name="IPAddress",
                namespace="Testing",
                attributes=[AttributeSchema(name="address", kind="IPHost")],
                uniqueness_constraints=[[constraint_path]],
            )
        ]
    )
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema_root)

    with pytest.raises(
        ValueError,
        match=rf"^TestingIPAddress\.uniqueness_constraints: .*only 'value' is supported.*\(`{constraint_path}`\)$",
    ):
        schema_branch.process()


def test_uniqueness_constraints_accepts_value_attribute_property() -> None:
    schema_root = SchemaRoot(
        nodes=[
            NodeSchema(
                name="IPAddress",
                namespace="Testing",
                attributes=[AttributeSchema(name="address", kind="IPHost")],
                uniqueness_constraints=[["address__value"]],
            )
        ]
    )
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema_root)
    schema_branch.process()

    assert schema_branch.get(name="TestingIPAddress", duplicate=False).uniqueness_constraints == [["address__value"]]


def test_uniqueness_constraints_allows_hfid_derived_non_value_property() -> None:
    schema_root = SchemaRoot(
        nodes=[
            NodeSchema(
                name="IPAddress",
                namespace="Testing",
                human_friendly_id=["name__value", "address__ip"],
                attributes=[
                    AttributeSchema(name="name", kind="Text"),
                    AttributeSchema(name="address", kind="IPHost"),
                ],
            )
        ]
    )
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema_root)
    schema_branch.process()

    assert schema_branch.get(name="TestingIPAddress", duplicate=False).uniqueness_constraints == [
        ["name__value", "address__ip"]
    ]


def test_uniqueness_constraints_allows_constraint_derived_from_inherited_hfid() -> None:
    schema_root = SchemaRoot(
        generics=[
            GenericSchema(
                name="Address",
                namespace="Testing",
                human_friendly_id=["name__value", "address__ip"],
                attributes=[
                    AttributeSchema(name="name", kind="Text"),
                    AttributeSchema(name="address", kind="IPHost"),
                ],
            )
        ],
        nodes=[
            NodeSchema(
                name="Host",
                namespace="Testing",
                inherit_from=["TestingAddress"],
                human_friendly_id=["name__value"],
            )
        ],
    )
    schema_branch = SchemaBranch(cache={}, name="test")
    schema_branch.load_schema(schema=schema_root)
    schema_branch.process()

    constraints = schema_branch.get(name="TestingHost", duplicate=False).uniqueness_constraints
    assert constraints == [["name__value", "address__ip"], ["name__value"]]


def test_uniqueness_constraints_allows_constraint_derived_from_previous_hfid() -> None:
    def build_schema_root(human_friendly_id: list[str]) -> SchemaRoot:
        return SchemaRoot(
            nodes=[
                NodeSchema(
                    name="Host",
                    namespace="Testing",
                    human_friendly_id=human_friendly_id,
                    attributes=[
                        AttributeSchema(name="name", kind="Text"),
                        AttributeSchema(name="address", kind="IPHost"),
                    ],
                )
            ]
        )

    stored_branch = SchemaBranch(cache={}, name="test")
    stored_branch.load_schema(schema=build_schema_root(["name__value", "address__ip"]))
    stored_branch.process()

    schema_branch = stored_branch.duplicate()
    schema_branch.load_schema(schema=build_schema_root(["name__value", "address__value"]))
    schema_branch.process()

    constraints = schema_branch.get(name="TestingHost", duplicate=False).uniqueness_constraints
    assert constraints == [["name__value", "address__ip"], ["name__value", "address__value"]]

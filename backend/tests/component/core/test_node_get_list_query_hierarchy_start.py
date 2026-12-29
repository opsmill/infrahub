from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.query.index_start import (
    INDEX_START_MAX_VISITED_VERTICES,
    NodeGetListIndexStartQuery,
    get_index_starts,
)
from infrahub.core.query.node import NodeGetListQuery
from infrahub.core.query.node_get_list_builder import NodeGetListQueryBuilder
from infrahub.core.timestamp import Timestamp

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase

MAIN = "main"
BRANCH = "branch2"
KYOTO_RACK = "\u212aYOTO-R\u0130"
"""A name whose lower case holds the letters k and i, spelled with characters outside ASCII."""


@dataclass
class HierarchyData:
    main: Branch
    branch: Branch
    before_changes: Timestamp
    """After every location exists on main, before any of them is renamed, deleted or moved."""
    names_by_id: dict[str, str]
    """The name each location was created with."""

    def get_branch(self, name: str) -> Branch:
        return self.main if name == MAIN else self.branch

    def names(self, node_ids: list[str]) -> list[str]:
        return sorted(self.names_by_id[node_id] for node_id in node_ids)


@pytest.fixture(scope="class")
async def hierarchy_data(
    db: InfrahubDatabase,
    default_branch_scope_class: Branch,
    hierarchical_location_data_scope_class: dict[str, Node],
) -> HierarchyData:
    """Three regions with two sites each and two racks per site, then changes on main and on a branch.

    On main:
    - beijing also holds the rack of KYOTO_RACK
    - after `before_changes`, chicago is renamed to chicago-loop and seattle-r2 is deleted

    On the branch:
    - europe is renamed to europa
    - paris-r1 moves to london, london-r1 is deleted and paris-r3 is created in paris
    """
    main = default_branch_scope_class
    location_ids = {name: node.id for name, node in hierarchical_location_data_scope_class.items()}

    async def create_rack(name: str, site: str, branch: Branch) -> None:
        rack = await Node.init(db=db, branch=branch, schema="LocationRack")
        await rack.new(db=db, name=name, parent=location_ids[site], status="online")
        await rack.save(db=db)
        location_ids[name] = rack.id

    async def rename(name: str, new_name: str, branch: Branch) -> None:
        location = await NodeManager.get_one(db=db, id=location_ids[name], branch=branch, raise_on_error=True)
        location.name.value = new_name
        await location.save(db=db)

    async def delete(name: str, branch: Branch) -> None:
        location = await NodeManager.get_one(db=db, id=location_ids[name], branch=branch, raise_on_error=True)
        await location.delete(db=db)

    await create_rack(name=KYOTO_RACK, site="beijing", branch=main)
    before_changes = Timestamp()
    await rename(name="chicago", new_name="chicago-loop", branch=main)
    await delete(name="seattle-r2", branch=main)

    branch = await create_branch(branch_name=BRANCH, db=db)
    await rename(name="europe", new_name="europa", branch=branch)
    moved = await NodeManager.get_one(db=db, id=location_ids["paris-r1"], branch=branch, raise_on_error=True)
    await moved.parent.update(db=db, data=location_ids["london"])
    await moved.save(db=db)
    await delete(name="london-r1", branch=branch)
    await create_rack(name="paris-r3", site="paris", branch=branch)

    return HierarchyData(
        main=main,
        branch=branch,
        before_changes=before_changes,
        names_by_id={location_id: name for name, location_id in location_ids.items()},
    )


@dataclass
class HierarchyListTestCase:
    name: str
    kind: str
    filters: dict[str, Any]
    expected: list[str]
    """The names the locations were created with."""
    branch: str = MAIN
    at_before_changes: bool = False
    partial_match: bool = False
    index_starts: int = 1
    """The number of filters the list query can enter from."""


HIERARCHY_LIST_TEST_CASES: list[HierarchyListTestCase] = [
    HierarchyListTestCase(
        name="parent", kind="LocationRack", filters={"parent__name__value": "paris"}, expected=["paris-r1", "paris-r2"]
    ),
    HierarchyListTestCase(
        name="node_above_the_parent",
        kind="LocationRack",
        filters={"parent__name__value": "europe"},
        expected=["london-r1", "london-r2", "paris-r1", "paris-r2"],
    ),
    HierarchyListTestCase(
        name="parents_in_a_list",
        kind="LocationRack",
        filters={"parent__name__values": ["paris", "seattle", "missing"]},
        expected=["paris-r1", "paris-r2", "seattle-r1"],
    ),
    HierarchyListTestCase(
        name="child", kind="LocationSite", filters={"children__name__value": "paris-r1"}, expected=["paris"]
    ),
    HierarchyListTestCase(
        name="node_below_the_children",
        kind="LocationRegion",
        filters={"children__name__value": "paris-r1"},
        expected=["europe"],
    ),
    HierarchyListTestCase(
        name="child_of_any_kind",
        kind="LocationGeneric",
        filters={"children__name__value": "paris-r1"},
        expected=["europe", "paris"],
    ),
    HierarchyListTestCase(
        name="enum_of_the_children",
        kind="LocationSite",
        filters={"children__status__value": "offline"},
        expected=["beijing", "chicago", "london", "paris", "singapore"],
    ),
    HierarchyListTestCase(
        name="kind_without_children", kind="LocationSite", filters={"parent__name__value": "paris"}, expected=[]
    ),
    HierarchyListTestCase(
        name="parent_and_name",
        kind="LocationRack",
        filters={"parent__name__value": "paris", "name__value": "paris-r2"},
        expected=["paris-r2"],
        index_starts=2,
    ),
    HierarchyListTestCase(
        name="old_name_of_parent", kind="LocationRack", filters={"parent__name__value": "chicago"}, expected=[]
    ),
    HierarchyListTestCase(
        name="old_name_of_parent_before_the_change",
        kind="LocationRack",
        filters={"parent__name__value": "chicago"},
        expected=["chicago-r1", "chicago-r2"],
        at_before_changes=True,
    ),
    HierarchyListTestCase(
        name="new_name_of_parent",
        kind="LocationRack",
        filters={"parent__name__value": "chicago-loop"},
        expected=["chicago-r1", "chicago-r2"],
    ),
    HierarchyListTestCase(
        name="deleted_node_before_the_change",
        kind="LocationRack",
        filters={"parent__name__value": "seattle"},
        expected=["seattle-r1", "seattle-r2"],
        at_before_changes=True,
    ),
    HierarchyListTestCase(
        name="parent_with_changes_on_branch",
        kind="LocationRack",
        filters={"parent__name__value": "paris"},
        expected=["paris-r2", "paris-r3"],
        branch=BRANCH,
    ),
    HierarchyListTestCase(
        name="new_parent_on_branch",
        kind="LocationRack",
        filters={"parent__name__value": "london"},
        expected=["london-r2", "paris-r1"],
        branch=BRANCH,
    ),
    HierarchyListTestCase(
        name="new_name_on_branch_above_the_parent",
        kind="LocationRack",
        filters={"parent__name__value": "europa"},
        expected=["london-r2", "paris-r1", "paris-r2", "paris-r3"],
        branch=BRANCH,
    ),
    HierarchyListTestCase(
        name="old_name_on_branch_above_the_parent",
        kind="LocationRack",
        filters={"parent__name__value": "europe"},
        expected=[],
        branch=BRANCH,
    ),
    HierarchyListTestCase(
        name="child_moved_on_branch",
        kind="LocationSite",
        filters={"children__name__value": "paris-r1"},
        expected=["london"],
        branch=BRANCH,
    ),
    HierarchyListTestCase(
        name="partial_name_of_parent_in_another_case",
        kind="LocationRack",
        filters={"parent__name__value": "PARI"},
        expected=["paris-r1", "paris-r2"],
        partial_match=True,
    ),
    HierarchyListTestCase(
        name="partial_name_of_child_with_characters_outside_ascii",
        kind="LocationSite",
        filters={"children__name__value": "kyoto-ri"},
        expected=["beijing"],
        partial_match=True,
    ),
    HierarchyListTestCase(
        name="partial_name_on_branch",
        kind="LocationRegion",
        filters={"children__name__value": "PARIS-R3"},
        expected=["europe"],
        branch=BRANCH,
        partial_match=True,
    ),
    HierarchyListTestCase(
        name="partial_name_too_short_for_the_index",
        kind="LocationSite",
        filters={"parent__name__value": "EU"},
        expected=["london", "paris"],
        partial_match=True,
        index_starts=0,
    ),
]


@dataclass
class HierarchySelectionTestCase:
    name: str
    kind: str
    filters: dict[str, Any]
    is_selected: bool


HIERARCHY_SELECTION_TEST_CASES: list[HierarchySelectionTestCase] = [
    HierarchySelectionTestCase(
        name="parent_with_few_nodes_below",
        kind="LocationRack",
        filters={"parent__name__value": "singapore"},
        is_selected=True,
    ),
    HierarchySelectionTestCase(
        name="parent_with_many_nodes_below",
        kind="LocationRack",
        filters={"parent__name__value": "europe"},
        is_selected=False,
    ),
    HierarchySelectionTestCase(
        name="child_of_a_kind_with_few_nodes",
        kind="LocationRegion",
        filters={"children__name__value": "singapore-r1"},
        is_selected=True,
    ),
    HierarchySelectionTestCase(
        name="value_of_most_children",
        kind="LocationRegion",
        filters={"children__status__value": "online"},
        is_selected=False,
    ),
]


class TestHierarchyStart:
    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in HIERARCHY_LIST_TEST_CASES])
    async def test_list_and_count_from_each_start(
        self, db: InfrahubDatabase, hierarchy_data: HierarchyData, test_case: HierarchyListTestCase
    ) -> None:
        branch = hierarchy_data.get_branch(name=test_case.branch)
        details: dict[str, Any] = {
            "schema": db.schema.get(name=test_case.kind, branch=branch, duplicate=False),
            "branch": branch,
            "filters": test_case.filters,
            "partial_match": test_case.partial_match,
        }
        index_starts = get_index_starts(db=db, **details)
        assert len(index_starts) == test_case.index_starts

        for index_start in [None, *index_starts]:
            query = await NodeGetListQuery.init(
                db=db,
                index_start=index_start,
                at=hierarchy_data.before_changes if test_case.at_before_changes else None,
                **details,
            )
            await query.execute(db=db)

            assert hierarchy_data.names(node_ids=query.get_node_ids()) == test_case.expected
            assert await query.count(db=db) == len(test_case.expected)

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in HIERARCHY_SELECTION_TEST_CASES])
    async def test_selected_start(
        self, db: InfrahubDatabase, hierarchy_data: HierarchyData, test_case: HierarchySelectionTestCase
    ) -> None:
        query = await NodeGetListQueryBuilder(db=db).build(
            schema=db.schema.get(name=test_case.kind, branch=hierarchy_data.main, duplicate=False),
            branch=hierarchy_data.main,
            filters=test_case.filters,
        )

        assert (query.index_start is not None) is test_case.is_selected


@pytest.fixture(scope="class")
async def crowded_site(
    db: InfrahubDatabase, default_branch_scope_class: Branch, hierarchical_location_schema_scope_class: None
) -> None:
    """A site with so many racks that a walk stops, among enough racks that the edges alone do not rule the start out.

    The names of the racks also exceed the number of values that a search of a part of a name reads.
    """
    site = await Node.init(db=db, branch=default_branch_scope_class, schema="LocationSite")
    region = await Node.init(db=db, branch=default_branch_scope_class, schema="LocationRegion")
    await region.new(db=db, name="crowded-region")
    await region.save(db=db)
    await site.new(db=db, name="crowded-site", parent=region)
    await site.save(db=db)
    await db.execute_query(
        query="""
        MATCH (site:Node {uuid: $site_id})
        UNWIND range(1, $rack_count) AS rack_number
        CREATE (rack:Node:LocationGeneric:LocationRack {uuid: "rack-" + toString(rack_number)})
        CREATE (:AttributeValue:AttributeValueIndexed {value: "Row " + toString(rack_number), is_default: false})
        WITH site, rack, rack_number
        WHERE rack_number <= $racks_in_site
        CREATE (rack)-[:IS_RELATED {hierarchy: "LocationGeneric"}]->(:Relationship {name: "parent__child"})
            -[:IS_RELATED {hierarchy: "LocationGeneric"}]->(site)
        """,
        params={
            "site_id": site.id,
            "rack_count": 3 * INDEX_START_MAX_VISITED_VERTICES,
            "racks_in_site": INDEX_START_MAX_VISITED_VERTICES // 2 + 1,
        },
        name="create_racks",
    )


class TestVisitedVerticesLimit:
    @pytest.mark.parametrize(
        "filters",
        [
            pytest.param({"parent__name__value": "crowded-site"}, id="walk_down_the_hierarchy"),
            pytest.param({"name__value": "row"}, id="values_that_contain_a_text"),
        ],
    )
    async def test_count_stops_at_the_limit(
        self, db: InfrahubDatabase, default_branch_scope_class: Branch, crowded_site: None, filters: dict[str, Any]
    ) -> None:
        schema = db.schema.get(name="LocationRack", branch=default_branch_scope_class, duplicate=False)
        index_starts = get_index_starts(
            db=db, schema=schema, branch=default_branch_scope_class, filters=filters, partial_match=True
        )
        assert len(index_starts) == 1

        query = NodeGetListIndexStartQuery(node_kind=schema.kind, index_starts=index_starts)
        await query.execute(db=db)

        assert query.get_selected_index_start() is None

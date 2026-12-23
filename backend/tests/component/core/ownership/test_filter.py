from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.ownership.constants import (
    MAX_INHERITANCE_DEPTH,
    OWNERS_IDS_FILTER,
    OWNERS_ISNULL_FILTER,
    SOURCES_IDS_FILTER,
)
from infrahub.core.ownership.models import NODE_SOURCES_HOLDER, NODE_TARGET_HOLDER, HolderKey
from infrahub.core.query.node import NodeGetListQuery
from infrahub.core.schema.schema_branch import SchemaBranch
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase
from tests.helpers.ownership import add_node, assert_filter_agrees_with_resolver, set_owners
from tests.helpers.planner_statistics import refresh_planner_statistics
from tests.helpers.query_plan import explain_plan_operators
from tests.helpers.schema.ownership import OWNERSHIP_SCHEMA

if TYPE_CHECKING:
    from infrahub.core.node import Node

DEFAULT_BRANCH = "main"
OTHER_BRANCH = "branch2"
GROUPS = ("dc-emea", "network-emea", "security", "deleted-group")
KINDS = ("TestSite", "TestTenant", "TestRack", "TestDevice", "TestLocation")
SITES_WITH_OWNERS = tuple(f"site-{level}" for level in range(MAX_INHERITANCE_DEPTH + 1))
SITE_BEYOND_DEPTH_LIMIT = f"site-{MAX_INHERITANCE_DEPTH + 1}"
PAGE_SIZE = 5
BEFORE_GROUP_DELETION = "before-group-deletion"


@dataclass
class FilterDataset:
    branches: dict[str, Branch]
    ids: dict[str, str]
    """The ID of each group and each node, by name."""

    times: dict[str, Timestamp]

    def names(self, node_ids: list[str]) -> list[str]:
        names_by_id = {node_id: name for name, node_id in self.ids.items()}
        return sorted(names_by_id[node_id] for node_id in node_ids)


@dataclass
class FilterTestCase:
    name: str
    branch: str
    kind: str
    filters: dict[str, Any]
    """A list of group names for the owner filter and the source filter."""

    expected: tuple[str, ...]
    at: str | None = None
    """The name of a time of the dataset to read at, instead of now."""


FILTER_TEST_CASES: list[FilterTestCase] = [
    FilterTestCase(
        name="parent_relationship_wins_over_hierarchy_parent",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={OWNERS_IDS_FILTER: ["dc-emea"]},
        expected=("rack-own-owners",),
    ),
    FilterTestCase(
        name="parent_relationship_two_levels",
        branch=DEFAULT_BRANCH,
        kind="TestDevice",
        filters={OWNERS_IDS_FILTER: ["network-emea"]},
        expected=("device-a",),
    ),
    FilterTestCase(
        name="any_of_the_owners_and_a_node_that_inherits_two_of_them_is_listed_one_time",
        branch=DEFAULT_BRANCH,
        kind="TestDevice",
        filters={OWNERS_IDS_FILTER: ["network-emea", "dc-emea", "security"]},
        expected=("device-a", "device-b"),
    ),
    FilterTestCase(
        name="generic_kind",
        branch=DEFAULT_BRANCH,
        kind="TestLocation",
        filters={OWNERS_IDS_FILTER: ["dc-emea"]},
        expected=(*SITES_WITH_OWNERS, "rack-own-owners"),
    ),
    FilterTestCase(
        name="deleted_owner_matches_nothing",
        branch=DEFAULT_BRANCH,
        kind="TestTenant",
        filters={OWNERS_IDS_FILTER: ["deleted-group"]},
        expected=(),
    ),
    FilterTestCase(
        name="deleted_source_still_matches",
        branch=DEFAULT_BRANCH,
        kind="TestTenant",
        filters={SOURCES_IDS_FILTER: ["deleted-group"]},
        expected=("tenant-of-deleted-group",),
    ),
    FilterTestCase(
        name="empty_list_of_owners_matches_nothing",
        branch=DEFAULT_BRANCH,
        kind="TestTenant",
        filters={OWNERS_IDS_FILTER: []},
        expected=(),
    ),
    FilterTestCase(
        name="no_owner_beyond_the_depth_limit",
        branch=DEFAULT_BRANCH,
        kind="TestSite",
        filters={OWNERS_ISNULL_FILTER: True},
        expected=(SITE_BEYOND_DEPTH_LIMIT,),
    ),
    FilterTestCase(
        name="no_owner_set_under_a_parent_with_owners",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={OWNERS_ISNULL_FILTER: True},
        expected=(
            "rack-no-owner",
            "rack-of-deleted-group",
            "rack-of-tenant-without-owners",
            "rack-of-tenant-a-with-a-deleted-owner",
        ),
    ),
    FilterTestCase(
        name="no_owner_inherited",
        branch=DEFAULT_BRANCH,
        kind="TestDevice",
        filters={OWNERS_ISNULL_FILTER: True},
        expected=("device-c", "device-d", "device-e"),
    ),
    FilterTestCase(
        name="with_an_owner",
        branch=DEFAULT_BRANCH,
        kind="TestDevice",
        filters={OWNERS_ISNULL_FILTER: False},
        expected=("device-a", "device-b"),
    ),
    FilterTestCase(
        name="owner_and_no_owner_together_match_nothing",
        branch=DEFAULT_BRANCH,
        kind="TestDevice",
        filters={OWNERS_IDS_FILTER: ["network-emea"], OWNERS_ISNULL_FILTER: True},
        expected=(),
    ),
    FilterTestCase(
        name="owner_filter_with_a_filter_on_node_ids",
        branch=DEFAULT_BRANCH,
        kind="TestSite",
        filters={OWNERS_IDS_FILTER: ["dc-emea"], "ids": ["site-1", SITE_BEYOND_DEPTH_LIMIT]},
        expected=("site-1",),
    ),
    FilterTestCase(
        name="no_owner_filter_with_an_attribute_filter",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={OWNERS_ISNULL_FILTER: True, "name__value": "rack-no-owner"},
        expected=("rack-no-owner",),
    ),
    FilterTestCase(
        name="no_owner_filter_with_ids_of_a_node_with_an_owner_and_a_node_without",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={OWNERS_ISNULL_FILTER: True, "ids": ["rack-a", "rack-no-owner"]},
        expected=("rack-no-owner",),
    ),
    FilterTestCase(
        name="no_owner_filter_with_a_source_filter",
        branch=DEFAULT_BRANCH,
        kind="TestTenant",
        filters={OWNERS_ISNULL_FILTER: True, SOURCES_IDS_FILTER: ["deleted-group"]},
        expected=("tenant-of-deleted-group",),
    ),
    FilterTestCase(
        name="owner_filter_with_an_indexed_attribute_filter_on_a_node_without_the_owner",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={OWNERS_IDS_FILTER: ["dc-emea"], "name__value": "rack-a"},
        expected=(),
    ),
    FilterTestCase(
        name="owner_filter_with_an_indexed_attribute_filter_on_the_same_node",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={OWNERS_IDS_FILTER: ["dc-emea"], "name__value": "rack-own-owners"},
        expected=("rack-own-owners",),
    ),
    FilterTestCase(
        name="source_filter_with_an_indexed_attribute_filter_on_a_node_without_the_source",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={SOURCES_IDS_FILTER: ["security"], "name__value": "rack-a"},
        expected=(),
    ),
    FilterTestCase(
        name="source_filter_with_an_indexed_attribute_filter_on_the_same_node",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={SOURCES_IDS_FILTER: ["security"], "name__value": "rack-own-owners"},
        expected=("rack-own-owners",),
    ),
    FilterTestCase(
        name="owner_filter_and_source_filter_together",
        branch=DEFAULT_BRANCH,
        kind="TestRack",
        filters={OWNERS_IDS_FILTER: ["dc-emea"], SOURCES_IDS_FILTER: ["security"]},
        expected=("rack-own-owners",),
    ),
    FilterTestCase(
        name="profile_that_gives_owners_only_to_an_attribute_does_not_hide_the_next_profile",
        branch=DEFAULT_BRANCH,
        kind="TestTenant",
        filters={OWNERS_IDS_FILTER: ["network-emea"]},
        expected=("tenant-a", "tenant-of-profiles"),
    ),
    FilterTestCase(
        name="no_owner_at_a_past_time",
        branch=DEFAULT_BRANCH,
        kind="TestTenant",
        filters={OWNERS_ISNULL_FILTER: True},
        expected=("tenant-changed-after-branch", "tenant-without-owners"),
        at=BEFORE_GROUP_DELETION,
    ),
    FilterTestCase(
        name="branch_does_not_read_an_owner_set_on_the_default_branch_after_the_branch",
        branch=OTHER_BRANCH,
        kind="TestTenant",
        filters={OWNERS_IDS_FILTER: ["security"]},
        expected=("tenant-a",),
    ),
    FilterTestCase(
        name="branch_moved_the_source",
        branch=OTHER_BRANCH,
        kind="TestRack",
        filters={SOURCES_IDS_FILTER: ["security"]},
        expected=("rack-a",),
    ),
    FilterTestCase(
        name="branch_owner_filter_and_source_filter_together",
        branch=OTHER_BRANCH,
        kind="TestRack",
        filters={OWNERS_IDS_FILTER: ["security"], SOURCES_IDS_FILTER: ["security"]},
        expected=("rack-a",),
    ),
    FilterTestCase(
        name="branch_removed_the_owner",
        branch=OTHER_BRANCH,
        kind="TestRack",
        filters={OWNERS_IDS_FILTER: ["network-emea"]},
        expected=(),
    ),
    FilterTestCase(
        name="branch_added_an_owner_and_set_a_node_back_to_inherit",
        branch=OTHER_BRANCH,
        kind="TestRack",
        filters={OWNERS_IDS_FILTER: ["security"]},
        expected=("rack-a", "rack-no-owner", "rack-own-owners"),
    ),
    FilterTestCase(
        name="branch_changed_the_parent",
        branch=OTHER_BRANCH,
        kind="TestDevice",
        filters={OWNERS_IDS_FILTER: ["dc-emea"]},
        expected=("device-a",),
    ),
    FilterTestCase(
        name="branch_set_no_owner_above_nodes_that_inherit",
        branch=OTHER_BRANCH,
        kind="TestSite",
        filters={OWNERS_ISNULL_FILTER: True},
        expected=(*SITES_WITH_OWNERS, SITE_BEYOND_DEPTH_LIMIT),
    ),
    FilterTestCase(
        name="branch_no_owner_inherited",
        branch=OTHER_BRANCH,
        kind="TestDevice",
        filters={OWNERS_ISNULL_FILTER: True},
        expected=("device-d", "device-e"),
    ),
]


class TestOwnerFilter:
    @pytest.fixture(scope="class")
    async def dataset(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> FilterDataset:
        branch = default_branch_scope_class
        registry.schema.register_schema(schema=OWNERSHIP_SCHEMA, branch=branch.name)
        branch.update_schema_hash()

        nodes: dict[str, Node] = {}
        for name in GROUPS:
            nodes[name] = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name=name)

        nodes["site-0"] = await add_node(db=db, kind="TestSite", name="site-0")
        for level in range(1, MAX_INHERITANCE_DEPTH + 2):
            nodes[f"site-{level}"] = await add_node(
                db=db, kind="TestSite", name=f"site-{level}", parent=nodes[f"site-{level - 1}"]
            )
        for name in ("tenant-a", "tenant-without-owners", "tenant-of-deleted-group", "tenant-changed-after-branch"):
            nodes[name] = await add_node(db=db, kind="TestTenant", name=name)
        for priority, name in enumerate(("attribute-profile", "tenant-profile"), start=1):
            nodes[name] = await add_node(db=db, kind="ProfileTestTenant", profile_name=name, profile_priority=priority)
        nodes["tenant-of-profiles"] = await add_node(
            db=db,
            kind="TestTenant",
            name="tenant-of-profiles",
            profiles=[nodes["attribute-profile"], nodes["tenant-profile"]],
        )
        racks = {
            "rack-a": "tenant-a",
            "rack-own-owners": "tenant-a",
            "rack-no-owner": "tenant-a",
            "rack-of-tenant-without-owners": "tenant-without-owners",
            "rack-of-deleted-group": "tenant-of-deleted-group",
            "rack-of-tenant-a-with-a-deleted-owner": "tenant-a",
        }
        for name, tenant in racks.items():
            nodes[name] = await add_node(
                db=db, kind="TestRack", name=name, parent=nodes["site-0"], tenant=nodes[tenant]
            )
        devices = {
            "device-a": "rack-a",
            "device-b": "rack-own-owners",
            "device-c": "rack-no-owner",
            "device-d": "rack-of-deleted-group",
            "device-e": "rack-of-tenant-a-with-a-deleted-owner",
        }
        for name, rack in devices.items():
            nodes[name] = await add_node(db=db, kind="TestDevice", name=name, rack=nodes[rack])
        ids = {name: node.id for name, node in nodes.items()}

        owners: dict[str, tuple[str, ...]] = {
            "site-0": ("dc-emea",),
            "tenant-a": ("network-emea",),
            "tenant-of-deleted-group": ("deleted-group",),
            "rack-own-owners": ("dc-emea", "security"),
            "rack-no-owner": (),
            "rack-of-tenant-a-with-a-deleted-owner": ("deleted-group",),
        }
        for name, group_names in owners.items():
            await set_owners(
                db=db, branch=branch, node_id=ids[name], owner_ids=tuple(ids[group] for group in group_names)
            )

        for node_name, source_name in (("rack-own-owners", "security"), ("tenant-of-deleted-group", "deleted-group")):
            await set_owners(
                db=db, branch=branch, node_id=ids[node_name], owner_ids=(ids[source_name],), holder=NODE_SOURCES_HOLDER
            )

        await set_owners(
            db=db,
            branch=branch,
            node_id=ids["tenant-profile"],
            owner_ids=(ids["network-emea"],),
            holder=NODE_TARGET_HOLDER,
        )
        name_holder = HolderKey.for_field(
            schema=registry.schema.get(name="TestTenant", branch=branch), field_name="name", given=True
        )
        assert name_holder is not None
        await set_owners(
            db=db, branch=branch, node_id=ids["attribute-profile"], owner_ids=(ids["security"],), holder=name_holder
        )

        times = {BEFORE_GROUP_DELETION: Timestamp()}
        await nodes["deleted-group"].delete(db=db)

        other_branch = await create_branch(branch_name=OTHER_BRANCH, db=db)
        # The two devices swap racks, so the owners of the old rack of each device differ from those of its new rack.
        for device_name, rack_name in (("device-a", "rack-own-owners"), ("device-b", "rack-a")):
            device = await NodeManager.get_one(db=db, branch=other_branch, id=ids[device_name], raise_on_error=True)
            await device.rack.update(db=db, data=nodes[rack_name])
            await device.save(db=db)
        await set_owners(db=db, branch=other_branch, node_id=ids["tenant-a"], owner_ids=(ids["security"],))
        await set_owners(db=db, branch=other_branch, node_id=ids["rack-no-owner"], owner_ids=None)
        await set_owners(db=db, branch=other_branch, node_id=ids["site-0"], owner_ids=())
        await set_owners(
            db=db, branch=other_branch, node_id=ids["rack-own-owners"], owner_ids=None, holder=NODE_SOURCES_HOLDER
        )
        await set_owners(
            db=db, branch=other_branch, node_id=ids["rack-a"], owner_ids=(ids["security"],), holder=NODE_SOURCES_HOLDER
        )
        await set_owners(db=db, branch=branch, node_id=ids["tenant-changed-after-branch"], owner_ids=(ids["security"],))

        return FilterDataset(branches={DEFAULT_BRANCH: branch, OTHER_BRANCH: other_branch}, ids=ids, times=times)

    @pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in FILTER_TEST_CASES])
    async def test_filter_lists_and_counts_the_nodes_that_match(
        self, db: InfrahubDatabase, dataset: FilterDataset, test_case: FilterTestCase
    ) -> None:
        branch = dataset.branches[test_case.branch]
        filters = dict(test_case.filters)
        for group_filter in (OWNERS_IDS_FILTER, SOURCES_IDS_FILTER):
            if group_filter in filters:
                filters[group_filter] = [dataset.ids[name] for name in filters[group_filter]]
        if "ids" in filters:
            filters["ids"] = [dataset.ids[name] for name in filters["ids"]]

        at = dataset.times[test_case.at] if test_case.at else None

        nodes = await NodeManager.query(db=db, schema=test_case.kind, branch=branch, filters=filters, at=at)
        count = await NodeManager.count(db=db, schema=test_case.kind, branch=branch, filters=filters, at=at)

        assert dataset.names([node.id for node in nodes]) == sorted(test_case.expected)
        assert count == len(test_case.expected)

    @pytest.mark.parametrize("branch_name", [DEFAULT_BRANCH, OTHER_BRANCH])
    @pytest.mark.parametrize("kind", KINDS)
    async def test_filter_agrees_with_the_owners_that_apply_to_each_node(
        self, db: InfrahubDatabase, dataset: FilterDataset, branch_name: str, kind: str
    ) -> None:
        live_groups = {dataset.ids[name]: name for name in GROUPS if name != "deleted-group"}
        await assert_filter_agrees_with_resolver(
            db=db, branch=dataset.branches[branch_name], kind=kind, live_groups=live_groups
        )

    async def test_filter_applies_before_pagination(self, db: InfrahubDatabase, dataset: FilterDataset) -> None:
        branch = dataset.branches[DEFAULT_BRANCH]
        filters = {OWNERS_IDS_FILTER: [dataset.ids["dc-emea"]]}
        pages: list[list[str]] = []
        for offset in range(0, len(SITES_WITH_OWNERS) + PAGE_SIZE, PAGE_SIZE):
            query = await NodeGetListQuery.init(
                db=db,
                schema=registry.schema.get(name="TestSite", branch=branch),
                branch=branch,
                filters=filters,
                limit=PAGE_SIZE,
                offset=offset,
            )
            await query.execute(db=db)
            pages.append(query.get_node_ids())

        listed = [node_id for page in pages for node_id in page]
        assert [len(page) for page in pages] == [PAGE_SIZE, PAGE_SIZE, PAGE_SIZE, 2, 0]
        assert len(listed) == len(set(listed))
        assert dataset.names(listed) == sorted(SITES_WITH_OWNERS)
        assert await NodeManager.count(db=db, schema="TestSite", branch=branch, filters=filters) == len(
            SITES_WITH_OWNERS
        )

    async def test_filter_on_no_owner_keeps_the_nodes_with_owners_out_of_the_rows(
        self, db: InfrahubDatabase, dataset: FilterDataset
    ) -> None:
        """A `Distinct` on rows that hold the list of the nodes with owners uses the memory of the list for each row."""
        branch = dataset.branches[DEFAULT_BRANCH]
        await refresh_planner_statistics(db=db)
        query = await NodeGetListQuery.init(
            db=db,
            schema=registry.schema.get(name="TestDevice", branch=branch),
            branch=branch,
            filters={OWNERS_ISNULL_FILTER: True},
        )

        operators = await explain_plan_operators(db=db, query=query)

        assert len([operator for operator in operators if "NOT n IN owner_filter_owned" in operator]) == 1
        assert not [
            operator for operator in operators if operator.startswith("Distinct") and "owner_filter_owned" in operator
        ]

    @pytest.mark.parametrize("branch_name", [DEFAULT_BRANCH, OTHER_BRANCH])
    @pytest.mark.parametrize(
        ("filter_name", "names"), [("ids", ["rack-a", "rack-no-owner"]), (SOURCES_IDS_FILTER, ["security"])]
    )
    async def test_filter_on_no_owner_starts_from_the_nodes_of_the_other_filter(
        self, db: InfrahubDatabase, dataset: FilterDataset, branch_name: str, filter_name: str, names: list[str]
    ) -> None:
        """Without this start, Neo4j reads every node of the kind to list a few of them."""
        branch = dataset.branches[branch_name]
        query = await NodeGetListQuery.init(
            db=db,
            schema=registry.schema.get(name="TestRack", branch=branch),
            branch=branch,
            filters={OWNERS_ISNULL_FILTER: True, filter_name: [dataset.ids[name] for name in names]},
        )

        operators = await explain_plan_operators(db=db, query=query)

        assert not [
            operator for operator in operators if operator.startswith("NodeByLabelScan") and "n:TestRack" in operator
        ]

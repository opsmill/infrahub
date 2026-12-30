"""The members of check definition target groups, and the values that a definition's parameters read from them."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.checks.members import CheckMemberLoader, GroupMember
from infrahub.core.constants import InfrahubKind
from infrahub.core.node import Node

from ._base import CheckInstanceStoreTestBase

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


class TestCheckMemberLoader(CheckInstanceStoreTestBase):
    async def test_loads_the_members_of_several_groups_and_the_parameter_values(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        tags = dataset["tags"]
        groups: dict[str, str] = {}
        for name, members in (("warm", ["red"]), ("cold", ["green", "blue"])):
            group = await Node.init(db=db, schema=InfrahubKind.STANDARDGROUP)
            await group.new(db=db, name=name, members=[tags[member] for member in members])
            await group.save(db=db)
            groups[name] = group.id
        loader = CheckMemberLoader(client=client, branch=default_branch.name)

        members_by_group = await loader.load_group_members(group_ids=[groups["warm"], groups["cold"], "missing-group"])

        assert {
            group_id: sorted(members, key=lambda member: member.display_label)
            for group_id, members in members_by_group.items()
        } == {
            groups["warm"]: [GroupMember(member_id=tags["red"].id, kind="TestingTag", display_label="red")],
            groups["cold"]: [
                GroupMember(member_id=tags["blue"].id, kind="TestingTag", display_label="blue"),
                GroupMember(member_id=tags["green"].id, kind="TestingTag", display_label="green"),
            ],
        }

        nodes = await loader.load_member_nodes(
            members=members_by_group[groups["cold"]], parameters={"tag": "name__value"}
        )

        assert set(nodes) == {tags["green"].id, tags["blue"].id}
        assert await nodes[tags["green"].id].extract(params={"tag": "name__value"}) == {"tag": "green"}

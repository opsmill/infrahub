"""The check instances of a check definition on a branch: creation, subscriptions, deletion and duplicates after a rebase."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.checks.instances import CheckInstanceDefinition, CheckInstanceSet
from infrahub.core import registry
from infrahub.core.constants import InfrahubKind
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.node import Node
from infrahub.core.protocols import CoreCheckInstance
from tests.helpers.branch_rebase import rebase_branch_graph

from ._base import CheckInstanceStoreTestBase, build_store, read_instances

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.checks.members import GroupMember
    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


async def create_instance(
    db: InfrahubDatabase, branch: Branch, definition_id: str, name: str, member: Node | None
) -> str:
    """Create a check instance directly in the database, as an earlier version or a rebase can leave it."""
    instance = await Node.init(db=db, schema=InfrahubKind.CHECKINSTANCE, branch=branch)
    await instance.new(db=db, name=name, definition=definition_id, object=member)
    await instance.save(db=db)
    return instance.id


class TestCheckInstanceStore(CheckInstanceStoreTestBase):
    async def test_creates_one_instance_per_member_once(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        definition = await self.create_definition(db=db, dataset=dataset, name="per-member", members=["red", "green"])
        branch = await create_branch(db=db, branch_name="per-member")
        store = build_store(client=client, branch=branch)
        red, green = dataset["tags"]["red"].id, dataset["tags"]["green"].id

        first = await store.write(
            definition=definition, members=self.members(dataset, "red", "green"), current_member_ids=None
        )
        second = await store.write(
            definition=definition, members=self.members(dataset, "red", "green"), current_member_ids=None
        )

        instances = await read_instances(db=db, branch=branch, definition_id=definition.definition_id)
        assert len(instances) == 2
        assert sorted(instances.values()) == sorted([("per-member: red", red), ("per-member: green", green)])
        assert first.subscriber_ids_by_member == {
            member_id: instance_id for instance_id, (_, member_id) in instances.items()
        }
        assert second.subscriber_ids_by_member == first.subscriber_ids_by_member
        assert await read_instances(db=db, branch=default_branch, definition_id=definition.definition_id) == {}

    async def test_creates_one_instance_without_member_for_a_global_check(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        definition = await self.create_definition(db=db, dataset=dataset, name="global", members=None)
        store = build_store(client=client, branch=default_branch)

        first = await store.write(definition=definition, members=[], current_member_ids=[])
        second = await store.write(definition=definition, members=[], current_member_ids=[])

        instances = await read_instances(db=db, branch=default_branch, definition_id=definition.definition_id)
        assert list(instances.values()) == [("global", None)]
        (instance_id,) = instances
        assert first.instance_id(member_id=None) == instance_id
        assert second.instance_id(member_id=None) == instance_id

    async def test_reports_the_instances_without_subscription(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        definition = await self.create_definition(db=db, dataset=dataset, name="subscribed", members=["red", "green"])
        store = build_store(client=client, branch=default_branch)
        created = await store.write(
            definition=definition, members=self.members(dataset, "red", "green"), current_member_ids=None
        )
        red_instance = created.instance_id(member_id=dataset["tags"]["red"].id)
        green_instance = created.instance_id(member_id=dataset["tags"]["green"].id)
        query = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERY)
        await query.new(db=db, name="subscribed-query", query="query { TestingTag { edges { node { id } } } }")
        await query.save(db=db)
        group = await Node.init(db=db, schema=InfrahubKind.GRAPHQLQUERYGROUP)
        await group.new(db=db, name="subscribed-group", query=query, subscribers=[red_instance])
        await group.save(db=db)

        loaded = await store.load(definition_ids=[definition.definition_id])

        assert loaded[definition.definition_id].subscribed_ids == {red_instance}
        assert loaded[definition.definition_id].subscriber_ids_by_member == {
            dataset["tags"]["red"].id: red_instance,
            dataset["tags"]["green"].id: green_instance,
        }

    async def test_loads_the_instances_of_several_definitions_at_once(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        targeted = await self.create_definition(db=db, dataset=dataset, name="several-a", members=["blue"])
        global_check = await self.create_definition(db=db, dataset=dataset, name="several-b", members=None)
        empty = await self.create_definition(db=db, dataset=dataset, name="several-c", members=["red"])
        store = build_store(client=client, branch=default_branch)
        targeted_instances = await store.write(
            definition=targeted, members=self.members(dataset, "blue"), current_member_ids=None
        )
        global_instances = await store.write(definition=global_check, members=[], current_member_ids=[])

        loaded = await store.load(
            definition_ids=[targeted.definition_id, global_check.definition_id, empty.definition_id]
        )

        assert set(loaded) == {targeted.definition_id, global_check.definition_id, empty.definition_id}
        assert loaded[targeted.definition_id].subscriber_ids_by_member == targeted_instances.subscriber_ids_by_member
        assert loaded[global_check.definition_id].instance_id(member_id=None) == global_instances.instance_id(
            member_id=None
        )
        assert loaded[empty.definition_id] == CheckInstanceSet()

    async def test_a_run_over_every_member_deletes_the_obsolete_instances(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        tags = dataset["tags"]
        targeted = await self.create_definition(db=db, dataset=dataset, name="obsolete", members=["red", "green"])
        global_check = await self.create_definition(db=db, dataset=dataset, name="obsolete-global", members=None)
        branch = await create_branch(db=db, branch_name="obsolete")
        store = build_store(client=client, branch=branch)
        created = await store.write(
            definition=targeted, members=self.members(dataset, "red", "green", "blue"), current_member_ids=None
        )
        without_member = await create_instance(
            db=db, branch=branch, definition_id=targeted.definition_id, name="obsolete", member=None
        )
        global_instances = await store.write(definition=global_check, members=[], current_member_ids=[])
        with_member = await create_instance(
            db=db,
            branch=branch,
            definition_id=global_check.definition_id,
            name="obsolete-global: red",
            member=tags["red"],
        )
        red, green, blue = (created.instance_id(member_id=tags[name].id) for name in ("red", "green", "blue"))
        global_instance = global_instances.instance_id(member_id=None)

        await store.write(definition=targeted, members=self.members(dataset, "red"), current_member_ids=None)
        assert set(await read_instances(db=db, branch=branch, definition_id=targeted.definition_id)) == {
            red,
            green,
            blue,
            without_member,
        }
        assert set(await read_instances(db=db, branch=branch, definition_id=global_check.definition_id)) == {
            global_instance,
            with_member,
        }

        remaining = await store.write(
            definition=targeted,
            members=self.members(dataset, "red", "green"),
            current_member_ids=[tags["red"].id, tags["green"].id],
        )
        remaining_global = await store.write(definition=global_check, members=[], current_member_ids=[])

        assert set(await read_instances(db=db, branch=branch, definition_id=targeted.definition_id)) == {red, green}
        assert remaining.subscriber_ids_by_member == {tags["red"].id: red, tags["green"].id: green}
        assert set(await read_instances(db=db, branch=branch, definition_id=global_check.definition_id)) == {
            global_instance
        }
        assert remaining_global.kept.keys() == {None}

    async def test_a_write_on_a_branch_leaves_the_default_branch_unchanged(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        tags = dataset["tags"]
        definition = await self.create_definition(db=db, dataset=dataset, name="isolated", members=["red", "green"])
        main_instances = await store_write(
            client=client, branch=default_branch, definition=definition, members=self.members(dataset, "red")
        )
        main_red = main_instances.instance_id(member_id=tags["red"].id)
        branch = await create_branch(db=db, branch_name="isolated")
        store = build_store(client=client, branch=branch)
        assert set(await read_instances(db=db, branch=branch, definition_id=definition.definition_id)) == {main_red}

        await store.write(
            definition=definition, members=self.members(dataset, "green"), current_member_ids=[tags["green"].id]
        )

        on_main = await read_instances(db=db, branch=default_branch, definition_id=definition.definition_id)
        assert on_main == {main_red: ("isolated: red", tags["red"].id)}
        on_branch = await read_instances(db=db, branch=branch, definition_id=definition.definition_id)
        assert sorted(on_branch.values()) == [("isolated: green", tags["green"].id)]

    async def test_keeps_the_most_recently_updated_instance_after_a_rebase(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        tags = dataset["tags"]
        definition = await self.create_definition(db=db, dataset=dataset, name="rebased", members=["red", "green"])
        branch = await create_branch(db=db, branch_name="rebased")
        branch_store = build_store(client=client, branch=branch)
        branch_instances = await branch_store.write(
            definition=definition, members=self.members(dataset, "red"), current_member_ids=None
        )
        main_instances = await store_write(
            client=client, branch=default_branch, definition=definition, members=self.members(dataset, "red")
        )
        branch_red = branch_instances.instance_id(member_id=tags["red"].id)
        main_red = main_instances.instance_id(member_id=tags["red"].id)
        assert branch_red is not None
        branch_instance = await NodeManager.get_one_by_id_or_default_filter(
            db=db, id=branch_red, kind=CoreCheckInstance, branch=branch
        )
        branch_instance.message.value = "updated after the default branch instance was created"
        await branch_instance.save(db=db)

        registered_branch = await registry.get_branch(db=db, branch=branch.name)
        await rebase_branch_graph(db=db, branch=registered_branch)

        assert set(await read_instances(db=db, branch=branch, definition_id=definition.definition_id)) == {
            branch_red,
            main_red,
        }
        loaded = await branch_store.load(definition_ids=[definition.definition_id])
        assert loaded[definition.definition_id].subscriber_ids_by_member == {tags["red"].id: branch_red}
        assert [instance.instance_id for instance in loaded[definition.definition_id].not_kept] == [main_red]

        narrowed = await branch_store.write(
            definition=definition, members=self.members(dataset, "red"), current_member_ids=None
        )
        assert narrowed.subscriber_ids_by_member == {tags["red"].id: branch_red}
        assert set(await read_instances(db=db, branch=branch, definition_id=definition.definition_id)) == {
            branch_red,
            main_red,
        }

        every_member = await branch_store.write(
            definition=definition,
            members=self.members(dataset, "red", "green"),
            current_member_ids=[tags["red"].id, tags["green"].id],
        )
        on_branch = await read_instances(db=db, branch=branch, definition_id=definition.definition_id)
        assert set(on_branch) == {branch_red, every_member.instance_id(member_id=tags["green"].id)}
        assert every_member.not_kept == ()
        assert set(await read_instances(db=db, branch=default_branch, definition_id=definition.definition_id)) == {
            main_red
        }


async def store_write(
    client: InfrahubClient, branch: Branch, definition: CheckInstanceDefinition, members: list[GroupMember]
) -> CheckInstanceSet:
    return await build_store(client=client, branch=branch).write(
        definition=definition, members=members, current_member_ids=None
    )

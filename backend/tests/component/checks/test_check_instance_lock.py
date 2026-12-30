"""Concurrent writes of the check instances of one check definition on one branch."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from infrahub.core.initialization import create_branch

from ._base import TAG_NAMES, CheckInstanceStoreTestBase, build_store, read_instances

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

    from infrahub.core.branch import Branch
    from infrahub.database import InfrahubDatabase


class TestCheckInstanceLock(CheckInstanceStoreTestBase):
    async def test_concurrent_writes_create_one_instance_per_member(
        self, db: InfrahubDatabase, default_branch: Branch, client: InfrahubClient, dataset: dict[str, Any]
    ) -> None:
        definition = await self.create_definition(db=db, dataset=dataset, name="concurrent", members=list(TAG_NAMES))
        branch = await create_branch(db=db, branch_name="concurrent")
        members = self.members(dataset, *TAG_NAMES)

        await asyncio.gather(
            build_store(client=client, branch=branch).write(
                definition=definition, members=members, current_member_ids=None
            ),
            build_store(client=client, branch=branch).write(
                definition=definition, members=members, current_member_ids=None
            ),
        )

        instances = await read_instances(db=db, branch=branch, definition_id=definition.definition_id)
        assert len(instances) == len(TAG_NAMES)
        assert sorted(str(member_id) for _, member_id in instances.values()) == sorted(
            dataset["tags"][name].id for name in TAG_NAMES
        )

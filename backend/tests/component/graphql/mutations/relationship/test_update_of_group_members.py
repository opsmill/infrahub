from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub.auth.session import AccountSession
from infrahub.auth.types import AuthType
from infrahub.core.constants import InfrahubKind, MetadataOptions
from infrahub.core.initialization import create_branch
from infrahub.core.manager import NodeManager
from infrahub.core.query.relationship import RelationshipGetPeerQuery
from infrahub.core.relationship import Relationship
from tests.helpers.affected_nodes import run_mutation_and_capture
from tests.helpers.nodes import create_node

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase

UPDATE_MEMBERS = """
mutation UpdateMembers($id: String!, $members: [RelatedNodeInput]) {
    CoreStandardGroupUpdate(data: { id: $id, members: { peers: $members } }) { ok }
}
"""


class TestUpdateOfGroupMembers:
    """The red and the green tag are members of the group on the default branch, and each test has its own branch."""

    @pytest.fixture(scope="class")
    async def session(self, create_test_admin_scope_class: Node) -> AccountSession:
        return AccountSession(
            authenticated=True, auth_type=AuthType.API, account_id=create_test_admin_scope_class.get_id()
        )

    @pytest.fixture(scope="class")
    async def tag_ids(
        self,
        db: InfrahubDatabase,
        default_branch_scope_class: Branch,
        register_core_models_schema_scope_class: SchemaBranch,
    ) -> dict[str, str]:
        default_branch_scope_class.update_schema_hash()
        tags = {
            name: await create_node(db=db, branch=default_branch_scope_class, kind=InfrahubKind.TAG, name=name)
            for name in ("red", "green")
        }
        return {name: tag.get_id() for name, tag in tags.items()}

    @pytest.fixture(scope="class")
    async def group(self, db: InfrahubDatabase, default_branch_scope_class: Branch, tag_ids: dict[str, str]) -> Node:
        return await create_node(
            db=db,
            branch=default_branch_scope_class,
            kind=InfrahubKind.STANDARDGROUP,
            name="palette",
            members=list(tag_ids.values()),
        )

    async def read_members(
        self, db: InfrahubDatabase, branch: Branch, group: Node, tag_ids: dict[str, str]
    ) -> dict[str, bool]:
        """Return whether the relationship to each member is protected, by name of the member."""
        query = await RelationshipGetPeerQuery.init(
            db=db,
            source_ids=[group.get_id()],
            schema=group.get_schema().get_relationship(name="members"),
            rel=Relationship,
            branch=branch,
            include_metadata=MetadataOptions.IS_PROTECTED,
        )
        await query.execute(db=db)
        is_protected = {str(peer.peer_id): peer.properties["is_protected"].value for peer in query.get_peers()}
        return {name: is_protected[tag_id] for name, tag_id in tag_ids.items() if tag_id in is_protected}

    async def test_update_protects_the_relationship_to_a_member_that_stays(
        self, db: InfrahubDatabase, session: AccountSession, group: Node, tag_ids: dict[str, str]
    ) -> None:
        branch = await create_branch(db=db, branch_name="protect-a-member")

        captured = await run_mutation_and_capture(
            db=db,
            branch=branch,
            account_session=session,
            source=UPDATE_MEMBERS,
            variables={
                "id": group.get_id(),
                "members": [{"id": tag_ids["red"], "_relation__is_protected": True}, {"id": tag_ids["green"]}],
            },
        )

        assert captured.errors is None
        members = await self.read_members(db=db, branch=branch, group=group, tag_ids=tag_ids)
        assert members == {"red": True, "green": False}

    async def test_update_that_names_a_deleted_member_is_refused(
        self, db: InfrahubDatabase, session: AccountSession, group: Node, tag_ids: dict[str, str]
    ) -> None:
        branch = await create_branch(db=db, branch_name="deleted-member")
        green = await NodeManager.get_one(db=db, id=tag_ids["green"], branch=branch, raise_on_error=True)
        await green.delete(db=db)

        captured = await run_mutation_and_capture(
            db=db,
            branch=branch,
            account_session=session,
            source=UPDATE_MEMBERS,
            variables={"id": group.get_id(), "members": [{"id": tag_ids["red"]}, {"id": tag_ids["green"]}]},
        )

        assert captured.errors
        assert f"Unable to find the node {tag_ids['green']} / CoreNode in the database." in captured.errors[0].message
        assert set(await self.read_members(db=db, branch=branch, group=group, tag_ids=tag_ids)) == {"red"}

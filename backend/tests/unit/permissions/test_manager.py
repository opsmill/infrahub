from __future__ import annotations

from typing import Any

from infrahub.auth.session import AnonymousSession
from infrahub.database import InfrahubDatabase
from infrahub.permissions.manager import PermissionManager
from infrahub.permissions.resolver import PermissionResolver


class UnusableDatabase(InfrahubDatabase):
    """A database that fails on any use, so that a test proves that the code under test reads nothing."""

    def __init__(self) -> None:
        pass

    def __getattribute__(self, name: str) -> Any:
        raise AssertionError(f"The permission manager used the database: {name}")


async def test_session_that_is_not_authenticated_has_no_group_and_reads_nothing() -> None:
    manager = PermissionManager(
        account_session=AnonymousSession(),
        resolver=PermissionResolver(
            permissions={"global_permissions": [], "object_permissions": []}, default_branch_name="main"
        ),
        loaded_permissions={"global_permissions": [], "object_permissions": []},
    )

    assert await manager.get_group_ids(db=UnusableDatabase()) == frozenset()

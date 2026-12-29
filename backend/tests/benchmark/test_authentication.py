"""Benchmarks of the reads that every authenticated request makes before it does its own work."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest

from infrahub.auth.auth import authentication_token
from infrahub.core import registry
from infrahub.core.account import fetch_permissions
from infrahub.core.branch import Branch
from infrahub.core.constants import GlobalPermissions, InfrahubKind, PermissionAction, PermissionDecision
from infrahub.core.initialization import create_branch
from infrahub.core.node import Node
from infrahub.database import InfrahubDatabase
from tests.benchmark.conftest import NBR_WARMUP, reset_database

API_TOKEN = "benchmark-token"
GROUP_COUNT = 5
OBJECT_PERMISSIONS_PER_ROLE = 10


@dataclass
class AccountWithToken:
    """An account that receives permissions from the role of each of its groups."""

    account_id: str
    branch: Branch


@pytest.fixture(scope="module")
async def account_with_token(db: InfrahubDatabase) -> AccountWithToken:
    default_branch = await reset_database(db=db)
    registry.schema.get_schema_branch(name=default_branch.name).process()

    account = await Node.init(db=db, schema=InfrahubKind.ACCOUNT)
    await account.new(db=db, name="benchmark", password="benchmark-password")
    await account.save(db=db)
    token = await Node.init(db=db, schema=InfrahubKind.ACCOUNTTOKEN)
    await token.new(db=db, token=API_TOKEN, account=account)
    await token.save(db=db)

    edit_default_branch = await Node.init(db=db, schema=InfrahubKind.GLOBALPERMISSION)
    await edit_default_branch.new(
        db=db, action=GlobalPermissions.EDIT_DEFAULT_BRANCH.value, decision=PermissionDecision.ALLOW_ALL.value
    )
    await edit_default_branch.save(db=db)

    for group_index in range(GROUP_COUNT):
        permissions = [edit_default_branch]
        for permission_index in range(OBJECT_PERMISSIONS_PER_ROLE):
            permission = await Node.init(db=db, schema=InfrahubKind.OBJECTPERMISSION)
            await permission.new(
                db=db,
                namespace="Test",
                name=f"Kind{group_index}x{permission_index}",
                action=PermissionAction.ANY.value,
                decision=PermissionDecision.ALLOW_ALL.value,
            )
            await permission.save(db=db)
            permissions.append(permission)
        role = await Node.init(db=db, schema=InfrahubKind.ACCOUNTROLE)
        await role.new(db=db, name=f"role-{group_index}", permissions=permissions)
        await role.save(db=db)
        group = await Node.init(db=db, schema=InfrahubKind.ACCOUNTGROUP)
        await group.new(db=db, name=f"group-{group_index}", roles=[role], members=[account])
        await group.save(db=db)

    branch = await create_branch(db=db, branch_name="benchmark-branch")
    return AccountWithToken(account_id=account.id, branch=branch)


def test_validate_an_api_token(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    account_with_token: AccountWithToken,
) -> None:
    kwargs = {"db": db, "api_key": API_TOKEN}
    assert exec_async(authentication_token, **kwargs).account_id == account_with_token.account_id
    for _ in range(NBR_WARMUP):
        exec_async(authentication_token, **kwargs)

    aio_benchmark(authentication_token, **kwargs)


def test_load_the_permissions_of_an_account_on_a_branch(
    exec_async: Callable[..., Any],
    aio_benchmark: Callable[..., Any],
    db: InfrahubDatabase,
    account_with_token: AccountWithToken,
) -> None:
    kwargs = {"db": db, "account_id": account_with_token.account_id, "branch": account_with_token.branch}
    permissions = exec_async(fetch_permissions, **kwargs)
    assert len(permissions["global_permissions"]) == GROUP_COUNT
    assert len(permissions["object_permissions"]) == GROUP_COUNT * OBJECT_PERMISSIONS_PER_ROLE
    for _ in range(NBR_WARMUP):
        exec_async(fetch_permissions, **kwargs)

    aio_benchmark(fetch_permissions, **kwargs)

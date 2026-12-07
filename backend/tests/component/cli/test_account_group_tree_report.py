from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from infrahub import config
from infrahub.cli.db_commands.account_group_tree_report import (
    GainedRole,
    account_group_tree_report,
    build_account_group_tree_report,
)
from infrahub.core.constants import InfrahubKind
from tests.helpers.ownership import add_node

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


@pytest.fixture
async def group_tree(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    first_account: Node,
    second_account: Node,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Build `dc` above `dc-emea` above `dc-emea-fra`, and `lab` with no parent. The group tree setting is off.

    The first account is a member of `dc-emea-fra`, the second account of `dc-emea` and of `dc-emea-fra`, and the
    third account of `lab`. `dc-emea` also has the role of `dc`.
    """
    monkeypatch.setattr(config.SETTINGS.security, "account_group_tree", False)
    third_account = await add_node(
        db=db, kind=InfrahubKind.ACCOUNT, name="Third Account", account_type="User", password="ThirdPassword123"
    )
    roles = {
        name: await add_node(db=db, kind=InfrahubKind.ACCOUNTROLE, name=name)
        for name in ("dc-role", "emea-role", "fra-role", "lab-role")
    }
    dc = await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="dc", roles=[roles["dc-role"]])
    emea = await add_node(
        db=db,
        kind=InfrahubKind.ACCOUNTGROUP,
        name="dc-emea",
        roles=[roles["emea-role"], roles["dc-role"]],
        parent=dc,
        members=[second_account],
    )
    await add_node(
        db=db,
        kind=InfrahubKind.ACCOUNTGROUP,
        name="dc-emea-fra",
        roles=[roles["fra-role"]],
        parent=emea,
        members=[first_account, second_account],
    )
    await add_node(
        db=db, kind=InfrahubKind.ACCOUNTGROUP, name="lab", roles=[roles["lab-role"]], members=[third_account]
    )


async def test_report_lists_the_roles_that_accounts_gain_from_parent_groups(
    db: InfrahubDatabase, group_tree: None
) -> None:
    report = await build_account_group_tree_report(db=db)

    assert report == [
        GainedRole(account="First Account", role="dc-role", group="dc"),
        GainedRole(account="First Account", role="dc-role", group="dc-emea"),
        GainedRole(account="First Account", role="emea-role", group="dc-emea"),
    ]


async def test_report_is_the_same_with_the_setting_on(
    db: InfrahubDatabase, group_tree: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    report_with_setting_off = await build_account_group_tree_report(db=db)
    monkeypatch.setattr(config.SETTINGS.security, "account_group_tree", True)

    assert await build_account_group_tree_report(db=db) == report_with_setting_off


async def test_report_without_a_parent_group_is_empty(
    db: InfrahubDatabase,
    default_branch: Branch,
    register_core_models_schema: SchemaBranch,
    first_account: Node,
) -> None:
    role = await add_node(db=db, kind=InfrahubKind.ACCOUNTROLE, name="lab-role")
    await add_node(db=db, kind=InfrahubKind.ACCOUNTGROUP, name="lab", roles=[role], members=[first_account])

    assert await build_account_group_tree_report(db=db) == []


async def test_command_prints_one_line_for_each_gained_role(
    db: InfrahubDatabase, group_tree: None, capsys: pytest.CaptureFixture[str]
) -> None:
    await account_group_tree_report(db=db)

    assert capsys.readouterr().out.splitlines() == [
        "Roles that accounts gain from parent groups with the account group tree setting on: 3",
        "  First Account: role dc-role, from group dc",
        "  First Account: role dc-role, from group dc-emea",
        "  First Account: role emea-role, from group dc-emea",
    ]

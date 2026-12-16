"""Port of frontend/app/tests/e2e/role-management/object-permissions.spec.ts.

Object permission CRUD: create (Builtin / Tag / view / deny for Administrator,
picking the kind by search under every namespace), verify, edit decision,
delete. Operates on bootstrap RBAC objects on a throwaway branch.
"""

from __future__ import annotations

import contextlib
import re
from typing import TYPE_CHECKING

import pytest
from helpers import generate_random_branch_name, get_data_table_row
from playwright.async_api import expect

pytestmark = pytest.mark.shard_foundation

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from data.handles import RbacHandle
    from helpers import BranchAPI
    from playwright.async_api import Page


class TestObjectPermissionsCrud:
    @pytest.fixture
    async def branch(self, branch_api: BranchAPI, data_rbac: RbacHandle) -> AsyncGenerator[str]:
        # The default "object:*:*:any:allow_all" permission is created by the rbac slice.
        name = generate_random_branch_name("object-permissions-")
        await branch_api.create(name)
        yield name
        with contextlib.suppress(Exception):
            await branch_api.delete(name)

    async def test_object_permission_crud(self, admin_page: Page, branch: str) -> None:
        # navigate to object permissions page
        await admin_page.goto(f"/role-management/object-permissions?branch={branch}")
        await expect(get_data_table_row(admin_page, "object:*:*:any:allow_all")).to_be_visible()

        # open create form and fill fields
        await admin_page.get_by_test_id("create-object-button").click()
        form = admin_page.get_by_role("dialog")
        namespace_select = form.get_by_role("button", name=re.compile(r"Namespace$"))
        kind_select = form.get_by_role("button", name=re.compile(r"Kind$"))
        action_select = form.get_by_role("combobox", name="Action *")
        await namespace_select.click()
        await admin_page.get_by_role("option", name="All namespaces").click()
        await kind_select.click()
        # The list's search field takes the focus when the list opens.
        await admin_page.keyboard.type("tag")
        await admin_page.get_by_role("option", name=re.compile(r"^Tag Builtin")).click()
        await expect(namespace_select).to_contain_text("Builtin")
        await expect(action_select).to_contain_text("any")
        await action_select.click()
        await admin_page.get_by_role("option", name="view").click()
        decision = admin_page.get_by_role("radiogroup", name="Decision")
        await expect(decision.get_by_role("radio", name="Allow in all branches")).to_be_checked()
        await decision.get_by_text("Deny everywhere").click()
        await admin_page.get_by_label("Roles").click()
        await admin_page.get_by_role("option", name="Administrator", exact=True).click()
        await admin_page.get_by_label("Roles").click()
        await admin_page.get_by_role("button", name="Save").click()
        await expect(admin_page.get_by_text("Object permission created!")).to_be_visible()

        # verify new permission in table
        row = get_data_table_row(admin_page, "object:Builtin:Tag:view:deny")
        await expect(row).to_be_visible()
        await expect(row.get_by_text("view", exact=True)).to_be_visible()
        await expect(row.get_by_text("Deny everywhere")).to_be_visible()
        await expect(row.get_by_text("Administrator")).to_be_visible()

        # open edit form and verify field values, then change decision
        await admin_page.get_by_test_id("actions-cell-object:Builtin:Tag:view:deny").click()
        await admin_page.get_by_role("menuitem", name="Edit").click()
        await expect(namespace_select).to_contain_text("Builtin")
        await expect(kind_select).to_contain_text("Tag")
        await expect(action_select).to_contain_text("view")
        decision = admin_page.get_by_role("radiogroup", name="Decision")
        await expect(decision.get_by_role("radio", name="Deny everywhere")).to_be_checked()
        await decision.get_by_text("Allow on other branches").click()
        await admin_page.get_by_role("button", name="Save").click()
        await expect(admin_page.get_by_text("Object permission updated!")).to_be_visible()

        # verify updated permission in table
        row = get_data_table_row(admin_page, "object:Builtin:Tag:view:allow_other")
        await expect(row).to_be_visible()
        await expect(row.get_by_text("view", exact=True)).to_be_visible()
        await expect(row.get_by_text("Allow on other branches")).to_be_visible()

        # delete the permission
        await admin_page.get_by_test_id("actions-cell-object:Builtin:Tag:view:allow_other").click()
        await admin_page.get_by_role("menuitem", name="Delete").click()
        await admin_page.get_by_test_id("modal-delete-confirm").click()
        await expect(admin_page.get_by_text("Object object:Builtin:Tag:view:allow_other deleted")).to_be_visible()
        await expect(get_data_table_row(admin_page, "object:Builtin:Tag:view:allow_other")).not_to_be_visible()

from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub_sdk.spec.menu import MenuFile

from tests.helpers.test_app import TestInfrahubApp

if TYPE_CHECKING:
    from infrahub_sdk import InfrahubClient

MENU_ITEM_NAME = "ReloadCollapsedGroup"


def _menu_file(item: dict) -> MenuFile:
    content = {
        "apiVersion": "infrahub.app/v1",
        "kind": "Menu",
        "spec": {"data": [item]},
    }
    menu_file = MenuFile(location="menu.yml", content=content)
    menu_file.validate_content()
    return menu_file


class TestMenuFileReload(TestInfrahubApp):
    async def test_menu_reload_without_collapsed_keeps_stored_value(self, client: InfrahubClient) -> None:
        await _menu_file({"namespace": "Custom", "name": MENU_ITEM_NAME, "label": "Reload", "collapsed": True}).process(
            client=client
        )
        stored = await client.get(kind="CoreMenuItem", hfid=["Custom", MENU_ITEM_NAME])
        assert stored.collapsed.value is True

        await _menu_file({"namespace": "Custom", "name": MENU_ITEM_NAME, "label": "Reload"}).process(client=client)
        reloaded = await client.get(kind="CoreMenuItem", hfid=["Custom", MENU_ITEM_NAME])

        assert reloaded.id == stored.id
        assert reloaded.collapsed.value is True

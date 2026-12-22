from typing import Any

from infrahub_sdk.transforms import InfrahubTransform

TALL_HEIGHT = 5


class WidgetIsTall(InfrahubTransform):
    query = "widget_height"

    async def transform(self, data: dict[str, Any]) -> bool:
        return data["TestingWidget"]["edges"][0]["node"]["height"]["value"] >= TALL_HEIGHT

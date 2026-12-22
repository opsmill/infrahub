from typing import Any

from infrahub_sdk.transforms import InfrahubTransform

TALL_HEIGHT = 5


class GadgetIsTall(InfrahubTransform):
    query = "gadget_height"

    async def transform(self, data: dict[str, Any]) -> bool:
        return data["TestingGadget"]["edges"][0]["node"]["height"]["value"] >= TALL_HEIGHT

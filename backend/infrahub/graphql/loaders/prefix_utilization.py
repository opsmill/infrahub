from typing import Any

from aiodataloader import DataLoader

from infrahub.core.branch.models import Branch
from infrahub.core.ipam.utilization_reader import PrefixUtilizationReader
from infrahub.core.timestamp import Timestamp


class PrefixUtilizationDataLoader(DataLoader[str, float | None]):
    """Compute the utilization of all the IP prefixes requested in the same pass with one read."""

    def __init__(
        self, reader: PrefixUtilizationReader, branch: Branch, at: Timestamp | None, *args: Any, **kwargs: Any
    ) -> None:
        super().__init__(*args, **kwargs)
        self.reader = reader
        self.branch = branch
        self.at = at

    async def batch_load_fn(self, keys: list[str]) -> list[float | None]:
        utilization_by_id = await self.reader.read(prefix_ids=keys, branch=self.branch, at=self.at)
        return [utilization_by_id.get(prefix_id) for prefix_id in keys]

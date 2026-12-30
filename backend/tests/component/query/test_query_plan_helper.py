from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from infrahub.core.query import Query, QueryType
from tests.helpers.query_plan import profile_peak_memory

if TYPE_CHECKING:
    from infrahub.database import InfrahubDatabase


class _CreateNodeQuery(Query):
    name = "create_node"
    type = QueryType.WRITE

    async def query_init(self, db: InfrahubDatabase, **kwargs: Any) -> None:
        self.add_to_query("CREATE (n:Node)")
        self.return_labels = ["count(n) AS created"]


async def test_profile_peak_memory_rejects_a_query_that_writes(db: InfrahubDatabase, empty_database: None) -> None:
    query = await _CreateNodeQuery.init(db=db)

    with pytest.raises(ValueError, match=r"create_node changed the database"):
        await profile_peak_memory(db=db, query=query)

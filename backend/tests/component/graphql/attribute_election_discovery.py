from __future__ import annotations

from collections import Counter
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from infrahub.core.query.node import NodeListGetAttributeQuery
    from infrahub.database import InfrahubDatabase


class Election(StrEnum):
    ATTRIBUTE = "HAS_ATTRIBUTE"
    VALUE = "HAS_VALUE"
    PROTECTION = "IS_PROTECTED"
    PROFILE = "profile HAS_SOURCE"


_ANCHORS = {
    Election.ATTRIBUTE: ("RETURN r AS r1", "r.branch_level DESC, r.from DESC"),
    Election.VALUE: ("RETURN r as r2, av", "r.branch_level DESC, r.from DESC"),
    Election.PROTECTION: (
        "RETURN r AS rel_isp, isp",
        "rel_isp.branch_level DESC, rel_isp.from DESC, rel_isp.status ASC",
    ),
    Election.PROFILE: (
        'RETURN r.status = "active" AS has_active_profile',
        "r.branch_level DESC, r.from DESC, r.status ASC",
    ),
}

type Row = tuple[str, str, str | int | float | bool | None, bool, bool, bool | None]


async def read_rows(
    db: InfrahubDatabase, query: NodeListGetAttributeQuery, without: Election | None = None
) -> Counter[Row]:
    rendered = query.render()
    text = rendered.text
    if without is not None:
        anchor, ordering = _ANCHORS[without]
        target = f"\n{anchor}\nORDER BY {ordering}\nLIMIT 1\n}}"
        assert text.count(target) == 1, f"Expected one rendered {without} election"
        text = text.replace(target, f"\n{anchor}\n}}", 1)

    records = await db.execute_query(query=text, params=rendered.params, name=query.name, type=query.type)
    return Counter(
        (
            record["n"]["uuid"],
            record["a"]["name"],
            record["av"]["value"],
            record["av"]["is_default"],
            record["isp"]["value"],
            record["is_from_profile"],
        )
        for record in records
    )

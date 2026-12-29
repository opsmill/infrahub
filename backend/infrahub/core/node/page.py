from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NodePage[PageItem]:
    nodes: list[PageItem]
    row_count: int
    """Rows of the list query, which can exceed the number of nodes when a listed node could not be loaded."""


def get_proven_total(offset: int | None, limit: int | None, row_count: int, max_total: int | None) -> int | None:
    """Return the number of nodes that match a list query when one page of it shows that number, or None.

    Args:
        offset: The number of matching nodes that the page skips.
        limit: The largest number of rows in the page. None and zero set no bound.
        row_count: The number of rows in the page.
        max_total: The largest total that the filters allow, or None when it is not known.

    """
    skipped = offset or 0
    if skipped and not row_count:
        return None

    is_last_page = not limit or row_count < limit
    seen = skipped + row_count
    return seen if is_last_page or seen == max_total else None

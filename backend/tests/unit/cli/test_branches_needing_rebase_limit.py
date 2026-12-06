from typing import Any
from unittest.mock import MagicMock

import pytest

from infrahub.cli.db import get_branches_needing_rebase, mark_branches_needing_rebase
from infrahub.core.branch import Branch
from infrahub.core.graph import GRAPH_VERSION

BRANCH_COUNT = 1005


def _fake_get_list(branches: list[MagicMock]) -> Any:
    async def get_list(*, limit: int | None = 1000, **_kwargs: Any) -> list[MagicMock]:
        return branches if limit is None else branches[:limit]

    return get_list


@pytest.fixture
def stale_branches(monkeypatch: pytest.MonkeyPatch) -> list[MagicMock]:
    branches = []
    for index in range(BRANCH_COUNT):
        branch = MagicMock()
        branch.name = f"branch-{index}"
        branch.graph_version = GRAPH_VERSION - 1
        branch.save = MagicMock(side_effect=_async_none)
        branches.append(branch)
    monkeypatch.setattr(Branch, "get_list", _fake_get_list(branches))
    return branches


async def _async_none(*_args: Any, **_kwargs: Any) -> None:
    return None


async def test_get_branches_needing_rebase_reads_every_branch(stale_branches: list[MagicMock]) -> None:
    result = await get_branches_needing_rebase(db=MagicMock())

    assert len(result) == len(stale_branches)


async def test_mark_branches_needing_rebase_reads_every_branch(stale_branches: list[MagicMock]) -> None:
    result = await mark_branches_needing_rebase(db=MagicMock())

    assert len(result) == len(stale_branches)

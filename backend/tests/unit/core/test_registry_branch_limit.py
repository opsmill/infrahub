from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from infrahub import lock
from infrahub.core import registry
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.tasks.registry import refresh_branches

BRANCH_COUNT = 1005


class _NoLock:
    async def __aenter__(self) -> None:
        return None

    async def __aexit__(self, *_args: object) -> None:
        return None


@pytest.fixture
def many_branches(monkeypatch: pytest.MonkeyPatch) -> list[Branch]:
    branches = [
        Branch(name=f"branch-{index}", status=BranchStatus.OPEN, is_default=False, sync_with_git=False)
        for index in range(BRANCH_COUNT)
    ]

    async def get_list(*, limit: int | None = 1000, **_kwargs: Any) -> list[Branch]:
        return branches if limit is None else branches[:limit]

    monkeypatch.setattr(Branch, "get_list", get_list)
    monkeypatch.setattr(registry, "_branch_object", Branch)
    monkeypatch.setattr(lock.registry, "local_schema_lock", MagicMock(return_value=_NoLock()))
    monkeypatch.setattr("infrahub.tasks.registry.update_branch_registry", AsyncMock())
    monkeypatch.setattr("infrahub.tasks.registry.create_branch_registry", AsyncMock())
    return branches


async def test_refresh_branches_reads_every_branch(
    many_branches: list[Branch], monkeypatch: pytest.MonkeyPatch
) -> None:
    purge = AsyncMock(return_value=set())
    monkeypatch.setattr(registry, "purge_inactive_branches", purge)

    await refresh_branches(db=MagicMock())

    assert len(purge.call_args.kwargs["active_branches"]) == len(many_branches)

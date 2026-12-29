from __future__ import annotations

import pytest

from infrahub.core.branch import Branch
from infrahub.core.merge.builder import build_branch_merge_orchestrator
from infrahub.exceptions import ValidationError
from tests.helpers.unusable_database import UnusableDatabase

from .helpers import RecordingDataConflictGate


async def test_merge_of_the_default_branch_into_itself_is_refused() -> None:
    default_branch = Branch(name="main", is_default=True)

    with pytest.raises(ValidationError, match=r"^Unable to merge the branch 'main' into itself$"):
        await build_branch_merge_orchestrator(
            db=UnusableDatabase(),
            source_branch=default_branch,
            destination_branch=default_branch,
            conflict_gate=RecordingDataConflictGate(order=[]),
        )

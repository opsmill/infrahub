from __future__ import annotations

import re

import pytest

from infrahub.core.branch import Branch
from infrahub.core.merge.operation_branches import OperationBranches

MAIN = Branch(name="main", is_default=True)
FEATURE = Branch(name="feature")


@pytest.mark.parametrize(
    ("source", "target"), [pytest.param(FEATURE, MAIN, id="merge"), pytest.param(MAIN, FEATURE, id="rebase")]
)
def test_roles_of_the_branches_do_not_depend_on_the_direction_of_the_operation(source: Branch, target: Branch) -> None:
    branches = OperationBranches(source=source, target=target)

    assert branches.source is source
    assert branches.target is target
    assert branches.user_branch is FEATURE
    assert branches.default_branch is MAIN


@pytest.mark.parametrize(
    ("source", "target", "message"),
    [
        pytest.param(
            MAIN,
            Branch(name="trunk", is_default=True),
            "Exactly one of the branches 'main' and 'trunk' must be the default branch",
            id="two_default_branches",
        ),
        pytest.param(
            FEATURE,
            Branch(name="other"),
            "Exactly one of the branches 'feature' and 'other' must be the default branch",
            id="no_default_branch",
        ),
    ],
)
def test_pair_without_exactly_one_default_branch_is_refused(source: Branch, target: Branch, message: str) -> None:
    with pytest.raises(ValueError, match=rf"^{re.escape(message)}$"):
        OperationBranches(source=source, target=target)

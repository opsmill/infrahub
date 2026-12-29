"""Pairs of a change made before an upgrade, which no stored schema change describes, and a load made after it."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING

import pytest

from infrahub.core.rebase.refusals import REUSED_KIND_NAME_REBASE_ADVICE, REUSED_NAME_REBASE_ADVICE
from infrahub.core.schema_change.candidate_comparer import SchemaCandidateComparer
from infrahub.core.schema_change.schema_processor import SavedSchemaProcessor
from infrahub.exceptions import MergeRefusedError
from tests.unit.core.rebase.upgrade_change_cases import (
    ADD_SIZE,
    ATTRIBUTE_CASES,
    DROPDOWN_CASES,
    INHERITANCE_CASES,
    KIND_CASES,
    NAME_BETWEEN_SECTIONS_CASES,
    NO_CHANGE,
    RELATIONSHIP_CASES,
    RENAME_FINISH_TO_COATING,
    RENAME_THE_DEVICE,
    SCHEMA_CHANGE_CASES,
)
from tests.unit.core.rebase.upgrade_changes import (
    BRANCHED_FROM,
    FEATURE,
    MAIN,
    RECORDS_GRAPH_VERSION,
    UPGRADED_AT,
    LoadRefusedError,
    branch_state,
    build_base_schema,
    plan_rebase,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.core.timestamp import Timestamp
    from tests.unit.core.rebase.upgrade_change_cases import SchemaChangeCase
    from tests.unit.core.rebase.upgrade_changes import BranchState

type Pair = tuple[str, str]
"""The name of the change made before the upgrade, then the name of the change made after it."""


class Difference(StrEnum):
    """How the plan of a pair differs from the plan of the same pair when every schema change is stored."""

    REFUSED_ONLY_WHEN_NOT_STORED = "refused_only_when_not_stored"
    REFUSED_ONLY_WHEN_STORED = "refused_only_when_stored"
    OTHER_FINAL_SCHEMA = "other_final_schema"
    NOT_THE_SCHEMA_OF_THE_BRANCH = "not_the_schema_of_the_branch"


@dataclass(frozen=True)
class ReusedNameCase:
    """A change that the difference between two schemas cannot state, because a name passes from one owner to another."""

    name: str
    names: list[str]
    """The names that the refusal states."""

    advice: str
    is_refused_when_stored: bool
    """Whether the plan also refuses the stored schema changes: it refuses a kind that takes the name of a removed one."""


NEW_BRANCH_ADVICE = (
    f"Make the changes of the branch '{FEATURE}' again on a new branch, which starts with the current schema of the "
    "default branch."
)
"""What the user does when the default branch reused the name."""

REUSED_NAME_CASES = [
    ReusedNameCase(
        name="attribute_rename_then_rename_another_to_the_freed_name",
        names=["TestingDevice", "color", "finish"],
        advice=REUSED_NAME_REBASE_ADVICE,
        is_refused_when_stored=False,
    ),
    ReusedNameCase(
        name="attribute_exchange_two_names",
        names=["TestingDevice", "color", "finish"],
        advice=REUSED_NAME_REBASE_ADVICE,
        is_refused_when_stored=False,
    ),
    ReusedNameCase(
        name="inheritance_rename_attribute_of_the_generic_then_rename_another_to_the_freed_name",
        names=["TestingDevice", "color", "serial"],
        advice=REUSED_NAME_REBASE_ADVICE,
        is_refused_when_stored=False,
    ),
    ReusedNameCase(
        name="inheritance_rename_then_rename_attribute_of_the_generic_to_the_freed_name",
        names=["TestingDevice", "color", "serial"],
        advice=REUSED_NAME_REBASE_ADVICE,
        is_refused_when_stored=False,
    ),
    ReusedNameCase(
        name="kind_rename_then_add_the_freed_name",
        names=["TestingCrate"],
        advice=REUSED_KIND_NAME_REBASE_ADVICE,
        is_refused_when_stored=False,
    ),
    ReusedNameCase(
        name="kind_exchange_two_names",
        names=["TestingCrate"],
        advice=REUSED_KIND_NAME_REBASE_ADVICE,
        is_refused_when_stored=False,
    ),
    ReusedNameCase(
        name="kind_remove_then_add_again",
        names=["TestingCrate"],
        advice=REUSED_KIND_NAME_REBASE_ADVICE,
        is_refused_when_stored=True,
    ),
    ReusedNameCase(
        name="kind_remove_then_rename_another_to_the_freed_name",
        names=["TestingCrate"],
        advice=REUSED_KIND_NAME_REBASE_ADVICE,
        is_refused_when_stored=True,
    ),
]

# A plan keeps the name under which a branch removed a kind, and refuses another kind that takes this name later. The
# stored schema changes remove the crate as the box, and the difference between the two schemas removes it as the crate.
DIFFERENCES_OF_A_KIND_RENAMED_THEN_REMOVED: dict[Pair, Difference] = {
    ("kind_rename_then_remove", "kind_add_the_freed_name"): Difference.REFUSED_ONLY_WHEN_NOT_STORED,
    ("kind_rename_then_remove", "kind_rename_another_to_the_freed_name"): Difference.REFUSED_ONLY_WHEN_NOT_STORED,
    ("kind_rename_then_remove", "kind_add_then_rename"): Difference.REFUSED_ONLY_WHEN_STORED,
}


@dataclass(frozen=True)
class PairsCase:
    name: str
    earlier: list[SchemaChangeCase]
    later: list[SchemaChangeCase]
    nbr_pairs: int
    """The pairs whose later change the schema accepts after the earlier one."""

    differences: dict[Pair, Difference] = field(default_factory=dict)


@pytest.fixture(scope="module")
def base_schema() -> SchemaBranch:
    return build_base_schema()


def _change(*, state: BranchState, case: SchemaChangeCase, after: Timestamp) -> BranchState | None:
    """Return the state of a branch after the loads of a change, or `None` when its schema refuses one of them."""
    for index, load in enumerate(case.loads, start=1):
        try:
            state = state.load(load, at=after.add(minutes=index))
        except LoadRefusedError:
            return None
    return state


def _list_pairs(
    *, state: BranchState, earlier: Sequence[SchemaChangeCase], later: Sequence[SchemaChangeCase]
) -> list[tuple[Pair, BranchState]]:
    """Return each pair that a user can make on the branch, with the state of the branch after it."""
    return [
        ((first.name, second.name), after_second)
        for first in earlier
        if (after_first := _change(state=state, case=first, after=BRANCHED_FROM)) is not None
        for second in later
        if (after_second := _change(state=after_first, case=second, after=UPGRADED_AT)) is not None
    ]


def _is_same_schema(first: SchemaBranch, second: SchemaBranch) -> bool:
    """Compare two schemas after the processing that the final check of a rebase gives them."""
    processed: list[SchemaBranch] = []
    for schema in (first, second):
        copy = schema.duplicate()
        SavedSchemaProcessor().process(schema=copy, default_branch_schema=copy)
        processed.append(copy)
    return not SchemaCandidateComparer().differing_kinds(direct_load_schema=processed[0], applied_schema=processed[1])


async def _plan_final_schema(
    *, default_branch: BranchState, branch: BranchState, stored_from: Timestamp, graph_version: int
) -> SchemaBranch | None:
    """Return the schema that the rebase plans for the branch, or `None` when it is refused."""
    try:
        merge_plan = await plan_rebase(
            default_branch=default_branch, branch=branch, stored_from=stored_from, graph_version=graph_version
        )
    except MergeRefusedError:
        return None
    return None if merge_plan.plan.refusals else merge_plan.plan.final_schema


async def _find_difference(*, default_branch: BranchState, branch: BranchState) -> Difference | None:
    planned = await _plan_final_schema(
        default_branch=default_branch,
        branch=branch,
        stored_from=UPGRADED_AT,
        graph_version=RECORDS_GRAPH_VERSION - 1,
    )
    planned_from_records = await _plan_final_schema(
        default_branch=default_branch,
        branch=branch,
        stored_from=BRANCHED_FROM,
        graph_version=RECORDS_GRAPH_VERSION,
    )
    if planned is None and planned_from_records is None:
        return None
    if planned is None:
        return Difference.REFUSED_ONLY_WHEN_NOT_STORED
    if planned_from_records is None:
        return Difference.REFUSED_ONLY_WHEN_STORED
    if not _is_same_schema(planned, planned_from_records):
        return Difference.OTHER_FINAL_SCHEMA
    if not default_branch.schema_changes and not _is_same_schema(planned, branch.schema):
        return Difference.NOT_THE_SCHEMA_OF_THE_BRANCH
    return None


def _without_reused_names(cases: list[SchemaChangeCase]) -> list[SchemaChangeCase]:
    reused_name_cases = {case.name for case in REUSED_NAME_CASES}
    return [case for case in cases if case.name not in reused_name_cases]


PAIRS_CASES = [
    PairsCase(
        name="attributes",
        earlier=_without_reused_names(ATTRIBUTE_CASES),
        later=[NO_CHANGE, *ATTRIBUTE_CASES],
        nbr_pairs=204,
    ),
    PairsCase(name="relationships", earlier=RELATIONSHIP_CASES, later=[NO_CHANGE, *RELATIONSHIP_CASES], nbr_pairs=229),
    PairsCase(
        name="kinds",
        earlier=_without_reused_names(KIND_CASES),
        later=[NO_CHANGE, *KIND_CASES],
        nbr_pairs=182,
        differences=DIFFERENCES_OF_A_KIND_RENAMED_THEN_REMOVED,
    ),
    PairsCase(
        name="inheritance",
        earlier=_without_reused_names(INHERITANCE_CASES),
        later=[NO_CHANGE, *INHERITANCE_CASES],
        nbr_pairs=132,
    ),
    PairsCase(
        name="names_between_sections",
        earlier=NAME_BETWEEN_SECTIONS_CASES,
        later=[NO_CHANGE],
        nbr_pairs=3,
    ),
    PairsCase(name="dropdown_choices", earlier=DROPDOWN_CASES, later=[NO_CHANGE, *DROPDOWN_CASES], nbr_pairs=18),
    PairsCase(name="no_change_before_the_upgrade", earlier=[NO_CHANGE], later=SCHEMA_CHANGE_CASES, nbr_pairs=72),
    PairsCase(
        name="any_change_then_a_rename_of_the_device",
        earlier=_without_reused_names(SCHEMA_CHANGE_CASES),
        later=[RENAME_THE_DEVICE],
        nbr_pairs=63,
    ),
]


@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in PAIRS_CASES])
async def test_change_before_the_upgrade_gives_the_plan_of_a_stored_one(
    base_schema: SchemaBranch, test_case: PairsCase
) -> None:
    default_branch = branch_state(name=MAIN, schema=base_schema)

    pairs = _list_pairs(
        state=branch_state(name=FEATURE, schema=base_schema), earlier=test_case.earlier, later=test_case.later
    )
    differences = {
        pair: difference
        for pair, branch in pairs
        if (difference := await _find_difference(default_branch=default_branch, branch=branch)) is not None
    }

    assert differences == test_case.differences
    assert len(pairs) == test_case.nbr_pairs


@pytest.mark.parametrize("changed_branch", [FEATURE, MAIN])
async def test_change_before_the_upgrade_gives_the_plan_of_a_stored_one_when_both_branches_changed(
    base_schema: SchemaBranch, changed_branch: str
) -> None:
    other_name = MAIN if changed_branch == FEATURE else FEATURE
    ((_, other),) = _list_pairs(
        state=branch_state(name=other_name, schema=base_schema), earlier=[RENAME_FINISH_TO_COATING], later=[ADD_SIZE]
    )

    pairs = _list_pairs(
        state=branch_state(name=changed_branch, schema=base_schema),
        earlier=_without_reused_names(SCHEMA_CHANGE_CASES),
        later=[NO_CHANGE, RENAME_THE_DEVICE],
    )
    differences: dict[Pair, Difference] = {}
    for pair, changed in pairs:
        states = {changed_branch: changed, other_name: other}
        difference = await _find_difference(default_branch=states[MAIN], branch=states[FEATURE])
        if difference is not None:
            differences[pair] = difference

    assert differences == {}
    assert len(pairs) == 127


@pytest.mark.parametrize("changed_branch", [FEATURE, MAIN])
@pytest.mark.parametrize("test_case", [pytest.param(tc, id=tc.name) for tc in REUSED_NAME_CASES])
async def test_name_reused_before_the_upgrade_is_refused_whatever_the_later_change(
    base_schema: SchemaBranch, test_case: ReusedNameCase, changed_branch: str
) -> None:
    unchanged = branch_state(name=MAIN if changed_branch == FEATURE else FEATURE, schema=base_schema)

    (without_later_change, *_) = pairs = _list_pairs(
        state=branch_state(name=changed_branch, schema=base_schema),
        earlier=[case for case in SCHEMA_CHANGE_CASES if case.name == test_case.name],
        later=[NO_CHANGE, *ATTRIBUTE_CASES, *KIND_CASES],
    )

    for _, changed in pairs:
        states = {changed_branch: changed, unchanged.name: unchanged}
        with pytest.raises(MergeRefusedError) as raised:
            await plan_rebase(
                default_branch=states[MAIN],
                branch=states[FEATURE],
                stored_from=UPGRADED_AT,
                graph_version=RECORDS_GRAPH_VERSION - 1,
            )
        assert raised.value.message.endswith(test_case.advice if changed_branch == FEATURE else NEW_BRANCH_ADVICE)
        for name in (changed_branch, *test_case.names):
            assert f"'{name}'" in raised.value.message

    states = {changed_branch: without_later_change[1], unchanged.name: unchanged}
    schema_from_records = await _plan_final_schema(
        default_branch=states[MAIN],
        branch=states[FEATURE],
        stored_from=BRANCHED_FROM,
        graph_version=RECORDS_GRAPH_VERSION,
    )
    assert (schema_from_records is None) == test_case.is_refused_when_stored

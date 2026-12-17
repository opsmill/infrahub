from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.proposed_change.branch_diff import get_modified_kinds

from .models import DefinitionSelect, DefinitionSelection, RegenerationTrigger
from .predicates import definition_changed, query_changed, repo_diff_or_none, transform_changed

if TYPE_CHECKING:
    from infrahub_sdk.diff import NodeDiff

    from infrahub.message_bus.types import ProposedChangeBranchDiff

    from .models import RegenerationDefinition
    from .profiles import ModifiedKindsExpander


class DefinitionChangeSelector:
    """Decide which changes of one branch select a definition that has a query.

    The changed kinds of the branch, widened by the expander, are computed once at construction and
    shared by every definition this selector evaluates.
    """

    def __init__(
        self,
        *,
        diff_summary: list[NodeDiff],
        branch_diff: ProposedChangeBranchDiff,
        schema_expander: ModifiedKindsExpander,
        branch: str,
    ) -> None:
        self._diff_summary = diff_summary
        self._branch_diff = branch_diff
        self._modified_kinds = set(
            schema_expander.expand(
                modified_kinds=get_modified_kinds(diff_summary=diff_summary, branch=branch), branch=branch
            )
        )

    def select(self, *, definition: RegenerationDefinition, query_kinds: set[str]) -> DefinitionSelection:
        outcomes = [
            (query_changed(definition=definition, diff_summary=self._diff_summary), DefinitionSelect.QUERY_CHANGED),
            (
                definition_changed(definition=definition, diff_summary=self._diff_summary),
                DefinitionSelect.DEFINITION_CHANGED,
            ),
        ]
        repo_diff = repo_diff_or_none(branch_diff=self._branch_diff, repository_id=definition.repository_id)
        if repo_diff is not None:
            outcomes.append(
                (transform_changed(definition=definition, repo_diff=repo_diff), DefinitionSelect.FILE_CHANGES)
            )

        flags = DefinitionSelect.NONE
        reasons: list[RegenerationTrigger] = []
        for outcome, flag in outcomes:
            flags = DefinitionSelect.add_flag(current=flags, flag=flag, condition=outcome.matched)
            if outcome.trigger is not None:
                reasons.append(outcome.trigger)

        flags = DefinitionSelect.add_flag(
            current=flags,
            flag=DefinitionSelect.MODIFIED_KINDS,
            condition=not self._modified_kinds.isdisjoint(query_kinds),
        )
        return DefinitionSelection(flags=flags, reasons=reasons)

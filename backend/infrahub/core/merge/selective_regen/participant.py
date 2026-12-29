from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

from .models import CascadeRole, FullRegeneration, PlannedRegeneration

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub_sdk.diff import NodeDiff

    from infrahub.core.regeneration.models import RegenerationTrigger
    from infrahub.workflows.models import WorkflowDefinition

    from .definition_selector.base import DefinitionSelectorBase
    from .models import CascadeSourceOutput, LoadedDefinition, RegenerationRequest


class CascadeParticipant[RequestT: RegenerationRequest](ABC):
    """A selector paired with its place in the merge regeneration cascade.

    Selection is the selector's concern; capturing output for the cascade is a separate one. A
    participant binds the two so a source and a terminal differ by composition rather than a flag,
    and is the single surface the follow-up drives -- it delegates to its selector rather than
    exposing it. The request type is carried so a source's output must match the selector it wraps.
    """

    role: CascadeRole

    def __init__(self, selector: DefinitionSelectorBase[Any, RequestT]) -> None:
        self._selector = selector

    @property
    def workflow(self) -> WorkflowDefinition:
        """The workflow that runs this participant's requests."""
        return self._selector.workflow

    @property
    def follows_repository_fallback(self) -> bool:
        """Whether this participant's definitions take part in the missing-fingerprint repository fallback."""
        return self._selector.follows_repository_fallback

    async def load(self, *, target_branch: str) -> list[LoadedDefinition[Any]]:
        """Load this participant's candidate definitions, each paired with its target group id.

        The group id is None for a check definition that targets no group.
        """
        return await self._selector.load_definitions(target_branch=target_branch)

    async def plan(
        self,
        *,
        loaded_definitions: list[LoadedDefinition[Any]],
        forced_repositories: dict[str, RegenerationTrigger],
        diff_summary: list[NodeDiff],
        target_branch: str,
        modified_kinds: list[str],
    ) -> PlannedRegeneration:
        """Select from the loaded definitions and turn the result into this participant's plan entry."""
        requests = await self._selector.select(
            loaded_definitions=loaded_definitions,
            forced_repositories=forced_repositories,
            diff_summary=diff_summary,
            target_branch=target_branch,
            modified_kinds=modified_kinds,
        )
        return self.to_entry(requests)

    def to_entry(self, requests: Sequence[RequestT]) -> PlannedRegeneration:
        """Turn this participant's selected requests into a plan entry carrying its cascade output."""
        return PlannedRegeneration(
            workflow=self.workflow,
            cascade_role=self.role,
            requests=requests,
            output=self._output(),
        )

    def consolidated_entry(self, requests: Sequence[RequestT]) -> PlannedRegeneration:
        """Collapse requests that target the same definition into a single dispatchable entry."""
        return self.to_entry(self._selector.consolidate(requests))

    def full_regeneration(self, *, target_branch: str) -> FullRegeneration:
        """The blanket regeneration of this participant's kind, for when selective output is unavailable."""
        return FullRegeneration(
            workflow=self._selector.full_regeneration_workflow,
            parameters=self._selector.full_regeneration_parameters(target_branch=target_branch),
        )

    @abstractmethod
    def _output(self) -> CascadeSourceOutput[RequestT] | None:
        """This participant's cascade output, or None when nothing downstream reselects from it."""


class CascadeSource[RequestT: RegenerationRequest](CascadeParticipant[RequestT]):
    """A participant whose output the cascade re-reads to reselect the terminals that consume it."""

    role = CascadeRole.SOURCE

    def __init__(
        self, selector: DefinitionSelectorBase[Any, RequestT], *, output: CascadeSourceOutput[RequestT]
    ) -> None:
        super().__init__(selector)
        self._source_output = output

    def _output(self) -> CascadeSourceOutput[RequestT]:
        return self._source_output


class CascadeTerminal[RequestT: RegenerationRequest](CascadeParticipant[RequestT]):
    """A participant that ends the cascade -- nothing downstream re-reads what it produces."""

    role = CascadeRole.TERMINAL

    def _output(self) -> None:
        return None

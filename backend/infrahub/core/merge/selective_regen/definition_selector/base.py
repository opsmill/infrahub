from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, ClassVar

from infrahub.core.regeneration.members import map_subscribers_by_member

from ..fallbacks import dependency_closure_trigger
from ..models import DefinitionModel

if TYPE_CHECKING:
    import logging
    from collections.abc import Collection, Sequence

    from infrahub_sdk.client import InfrahubClient
    from infrahub_sdk.diff import NodeDiff

    from infrahub.core.regeneration.models import MemberSubscriber, RegenerationTrigger
    from infrahub.workflows.models import WorkflowDefinition

    from ..gate import DefinitionGate
    from ..impacted import ImpactedSubscriberResolver
    from ..models import LoadedDefinition


def _narrow_members_filter(rendered_members: list[str], total_members: int) -> list[str]:
    """Reduce the rendered members to the filter a regeneration request should carry.

    An empty filter means "every member", so only narrow to a strict subset that renders; when every
    member renders, the empty filter lets the whole group be resolved at execution time.
    """
    if len(rendered_members) == total_members:
        return []
    return rendered_members


class DefinitionSelectorBase[DefinitionT: DefinitionModel, RequestT](ABC):
    """Shared skeleton for narrowing a merge's regeneration to the definitions and members it touched.

    The template gates each definition, reconciles it against the members of its live target group,
    resolves which subscribers the diff actually impacted, and drops any definition whose members all
    fall away. A definition without a target group is selected or dropped as a whole. Subclasses supply
    the kind-specific steps: loading the definitions with their group, fetching that group, deciding a
    single member's re-render, and building the run request.
    """

    follows_repository_fallback: ClassVar[bool]
    """Whether every definition of this kind in a repository runs when a definition of that repository has no fingerprint."""
    subscriber_kind: str
    workflow: WorkflowDefinition
    """The workflow that runs this selector's requests."""
    full_regeneration_workflow: WorkflowDefinition
    """The workflow that regenerates every definition of this kind, ignoring selective narrowing."""
    subscriber_relationships: tuple[str, ...] = ("object",)
    """The relationships loaded with each subscriber; a selector that reads whether one is subscribed adds its groups."""

    def __init__(
        self,
        client: InfrahubClient,
        gate: DefinitionGate,
        impacted_resolver: ImpactedSubscriberResolver,
        log: logging.Logger | logging.LoggerAdapter[logging.Logger],
    ) -> None:
        self.client = client
        self.gate = gate
        self.impacted_resolver = impacted_resolver
        self.log = log

    async def select(
        self,
        *,
        loaded_definitions: list[LoadedDefinition[DefinitionT]],
        forced_repositories: dict[str, RegenerationTrigger],
        diff_summary: list[NodeDiff],
        target_branch: str,
        modified_kinds: list[str],
    ) -> list[RequestT]:
        """Return one regeneration request per definition the merge diff requires be reprocessed.

        Each request is narrowed to the members whose inputs the diff actually changed; a definition
        left with no members to render produces no request, and a selected definition without a target
        group produces a request with no members. Every uncertain signal widens the
        selection rather than narrows it, so the result never omits a member the merge may have
        affected.
        """
        requests: list[RequestT] = []
        for loaded in loaded_definitions:
            definition = loaded.definition
            query_report = self.impacted_resolver.analyze(
                query_payload=definition.query_payload, query_branch=target_branch
            )
            gate_result = self.gate.evaluate(
                definition=definition,
                diff_summary=diff_summary,
                modified_kinds=modified_kinds,
                read_kinds=query_report.impacted_models,
                group_id=loaded.group_id,
            )

            # A definition whose change signal cannot be trusted regenerates all of its members
            # rather than risk narrowing away one the merge affected.
            repository_trigger = (
                forced_repositories.get(definition.repository_id) if self.follows_repository_fallback else None
            )
            candidate_triggers = (
                repository_trigger,
                dependency_closure_trigger(definition),
                *self._definition_triggers(definition),
            )
            forced_triggers = [trigger for trigger in candidate_triggers if trigger is not None]
            for trigger in forced_triggers:
                self.log.debug(trigger.detail)
            forced = bool(forced_triggers)

            if not (gate_result.selected or forced):
                continue
            regenerate_all_members = gate_result.regenerate_all_members or forced

            if loaded.group_id is None:
                requests.append(self._build_request(definition=definition, target_branch=target_branch, members=[]))
                continue

            subscriber_by_member = await self._map_subscribers_by_member(
                definition=definition, target_branch=target_branch
            )
            member_ids = await self._fetch_member_ids(definition=definition, target_branch=target_branch)
            impacted: Collection[str] = ()
            if not regenerate_all_members:
                # The merge target branch is the branch the definition's query is analysed against.
                selection = await self.impacted_resolver.resolve(
                    query_report=query_report,
                    diff_summary=diff_summary,
                    query_branch=target_branch,
                    subscriber_kind=self.subscriber_kind,
                    every_target=[subscriber.subscriber_id for subscriber in subscriber_by_member.values()],
                )
                impacted = set(selection.ids)
                if selection.widening is not None:
                    self.log.info(
                        f"{definition.definition_name}: {selection.widening.detail}. "
                        f"All {definition.instance_noun} will be processed."
                    )

            rendered_members = [
                member_id
                for member_id in member_ids
                if self._should_render_member(
                    subscriber=subscriber_by_member.get(member_id),
                    regenerate_all_members=regenerate_all_members,
                    impacted=impacted,
                )
            ]
            if not rendered_members:
                continue
            members = _narrow_members_filter(rendered_members, len(member_ids))
            requests.append(self._build_request(definition=definition, target_branch=target_branch, members=members))
        return requests

    def unnarrowed_request(self, *, definition: DefinitionT, target_branch: str) -> RequestT:
        """Build the request that regenerates every member of the definition."""
        return self._build_request(definition=definition, target_branch=target_branch, members=[])

    def full_regeneration_parameters(self, *, target_branch: str) -> dict[str, Any]:
        """Parameters for the blanket regeneration of this kind; extended by kinds that need more."""
        return {"branch": target_branch}

    def consolidate(self, requests: Sequence[RequestT]) -> Sequence[RequestT]:
        """Combine this selector's requests before dispatch; by default each is dispatched as-is.

        Overridden where several requests can target the same definition (an artifact selected by both
        the merge diff and a generator's output), so the follow-up submits one request per definition
        without knowing how to merge them.
        """
        return requests

    def _definition_triggers(self, definition: DefinitionT) -> Sequence[RegenerationTrigger]:  # noqa: ARG002
        """Triggers of this kind that force every member of the definition; none by default."""
        return ()

    def _should_render_member(
        self, *, subscriber: MemberSubscriber | None, regenerate_all_members: bool, impacted: Collection[str]
    ) -> bool:
        return self._should_render(
            subscriber_id=subscriber.subscriber_id if subscriber else None,
            subscribed=subscriber.subscribed if subscriber else False,
            regenerate_all_members=regenerate_all_members,
            impacted=impacted,
        )

    async def _map_subscribers_by_member(
        self, *, definition: DefinitionT, target_branch: str
    ) -> dict[str, MemberSubscriber]:
        """Map each member to its existing subscriber for this definition on the branch, and whether it is subscribed.

        A member with no resolvable existing subscriber is absent from the map, so it is treated as
        new and always regenerated; orphan records whose target no longer resolves are skipped. The
        map lets each member's re-render be decided without a further per-member lookup.
        """
        existing = await self.client.filters(
            kind=self.subscriber_kind,
            definition__ids=[definition.definition_id],
            include=list(self.subscriber_relationships),
            branch=target_branch,
        )
        return map_subscribers_by_member(
            existing_subscribers=existing, definition_name=definition.definition_name, log=self.log
        )

    @abstractmethod
    async def load_definitions(self, *, target_branch: str) -> list[LoadedDefinition[DefinitionT]]:
        """Load the candidate definitions for this kind, each paired with its target group id."""

    @abstractmethod
    async def _fetch_member_ids(self, *, definition: DefinitionT, target_branch: str) -> list[str]:
        """Return the ids of the members of the definition's live target group on the merge target branch."""

    @abstractmethod
    def _should_render(
        self, *, subscriber_id: str | None, subscribed: bool, regenerate_all_members: bool, impacted: Collection[str]
    ) -> bool:
        """Whether a single member's subscriber must be regenerated."""

    @abstractmethod
    def _build_request(self, *, definition: DefinitionT, target_branch: str, members: list[str]) -> RequestT:
        """Build the regeneration request dispatched for a selected definition."""

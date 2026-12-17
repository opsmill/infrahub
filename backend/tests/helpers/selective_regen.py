from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from infrahub.core.merge.selective_regen.definition_selector.base import DefinitionSelectorBase
from infrahub.core.merge.selective_regen.gate import DefinitionGate
from infrahub.core.merge.selective_regen.impacted import ImpactedSubscriberResolver
from infrahub.core.merge.selective_regen.models import (
    DefinitionModel,
    GateResult,
    LoadedDefinition,
)
from infrahub.core.regeneration.models import MemberSubscriber, TargetSelection
from infrahub.generators.models import ProposedChangeGeneratorDefinition, RequestGeneratorDefinitionRun
from infrahub.git.models import RequestArtifactDefinitionGenerate
from infrahub.graphql.analyzer import GraphQLQueryReport
from infrahub.message_bus.types import ProposedChangeArtifactDefinition
from infrahub.workflows.catalogue import (
    REQUEST_ARTIFACT_DEFINITION_GENERATE,
    REQUEST_GENERATOR_DEFINITION_RUN,
    TRIGGER_ARTIFACT_DEFINITION_GENERATE,
    TRIGGER_GENERATOR_DEFINITION_RUN,
)

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from infrahub_sdk.diff import NodeDiff

    from infrahub.core.timestamp import Timestamp


class StubCascadeSourceOutput:
    """A CascadeSourceOutput that captures nothing, for source doubles that only exercise selection."""

    async def capture(self, *, since: Timestamp, requests: Sequence[object]) -> list[NodeDiff]:
        return []


class RecordingGeneratorDiffCapturer:
    """A GeneratorMutationDiffCapturer double: records its calls and returns its diff unchanged."""

    def __init__(self) -> None:
        self.calls: list[tuple[Timestamp, list[str]]] = []
        self.result: list[NodeDiff] = []

    async def capture(self, *, since: Timestamp, generator_definition_names: list[str]) -> list[NodeDiff]:
        self.calls.append((since, generator_definition_names))
        return self.result


class RejectingGate(DefinitionGate):
    """A gate that selects nothing, so only the untrusted-signal fallback can force a definition."""

    def __init__(self) -> None:
        pass

    def evaluate(
        self,
        *,
        definition: object,
        diff_summary: list[NodeDiff],
        modified_kinds: list[str],
        read_kinds: Collection[str],
        group_id: str | None,
    ) -> GateResult:
        return GateResult(regenerate_all_members=False, selected=False)


class NoImpactResolver(ImpactedSubscriberResolver):
    """A resolver that reports no impacted subscribers."""

    def analyze(self, *, query_payload: str, query_branch: str) -> GraphQLQueryReport:
        return GraphQLQueryReport(queries=[])

    async def resolve(
        self,
        *,
        query_report: GraphQLQueryReport,
        diff_summary: list[NodeDiff],
        query_branch: str,
        subscriber_kind: str,
        every_target: list[str],
    ) -> TargetSelection:
        return TargetSelection(ids=[])


class ForcingTemplateSelector[DefinitionT: DefinitionModel, RequestT](DefinitionSelectorBase[DefinitionT, RequestT]):
    """Runs the real select template with a rejecting gate and no impacted subscribers.

    Only the untrusted-signal fallback can produce a request, so the result isolates whether a
    definition is force-regenerated rather than selected by the diff.
    """

    subscriber_kind = "TestSubscriber"
    follows_repository_fallback = True

    def __init__(
        self, *, definitions: list[DefinitionT], member_ids: list[str], subscriber_by_member: dict[str, str]
    ) -> None:
        self.gate = RejectingGate()
        self.impacted_resolver = NoImpactResolver()
        self.log = logging.getLogger("test_selective_regen")
        self._definitions = definitions
        self._member_ids = member_ids
        self._subscriber_by_member = subscriber_by_member

    async def load_definitions(self, *, target_branch: str) -> list[LoadedDefinition[DefinitionT]]:
        return [LoadedDefinition(definition=definition, group_id="grp-1") for definition in self._definitions]

    async def _map_subscribers_by_member(
        self, *, definition: DefinitionT, target_branch: str
    ) -> dict[str, MemberSubscriber]:
        return {
            member_id: MemberSubscriber(subscriber_id=subscriber_id, subscribed=True)
            for member_id, subscriber_id in self._subscriber_by_member.items()
        }

    async def _fetch_member_ids(self, *, definition: DefinitionT, target_branch: str) -> list[str]:
        return self._member_ids

    def _should_render(
        self, *, subscriber_id: str | None, subscribed: bool, regenerate_all_members: bool, impacted: Collection[str]
    ) -> bool:
        return not subscriber_id or not subscribed or regenerate_all_members or subscriber_id in impacted


class GeneratorForcingSelector(
    ForcingTemplateSelector[ProposedChangeGeneratorDefinition, RequestGeneratorDefinitionRun]
):
    workflow = REQUEST_GENERATOR_DEFINITION_RUN
    full_regeneration_workflow = TRIGGER_GENERATOR_DEFINITION_RUN

    def _build_request(
        self, *, definition: ProposedChangeGeneratorDefinition, target_branch: str, members: list[str]
    ) -> RequestGeneratorDefinitionRun:
        return RequestGeneratorDefinitionRun(
            branch=target_branch, generator_definition=definition, target_members=members
        )


class ArtifactForcingSelector(
    ForcingTemplateSelector[ProposedChangeArtifactDefinition, RequestArtifactDefinitionGenerate]
):
    workflow = REQUEST_ARTIFACT_DEFINITION_GENERATE
    full_regeneration_workflow = TRIGGER_ARTIFACT_DEFINITION_GENERATE

    def _build_request(
        self, *, definition: ProposedChangeArtifactDefinition, target_branch: str, members: list[str]
    ) -> RequestArtifactDefinitionGenerate:
        return RequestArtifactDefinitionGenerate(
            branch=target_branch,
            artifact_definition_id=definition.definition_id,
            artifact_definition_name=definition.definition_name,
            members=members,
        )


class PassthroughExpander:
    """A ModifiedKindsExpander that returns the changed kinds unchanged, isolating schema-driven widening."""

    def expand(self, *, modified_kinds: list[str], branch: str) -> list[str]:
        return modified_kinds


class AppendingExpander:
    """A ModifiedKindsExpander that widens the changed kinds with one extra kind, so its use is observable."""

    def __init__(self, extra_kind: str) -> None:
        self.extra_kind = extra_kind

    def expand(self, *, modified_kinds: list[str], branch: str) -> list[str]:
        return [*modified_kinds, self.extra_kind]

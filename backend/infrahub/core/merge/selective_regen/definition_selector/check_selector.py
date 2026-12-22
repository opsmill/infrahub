from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.checks.members import CheckMemberLoader
from infrahub.checks.models import CheckDefinitionModel, CheckDefinitionRunSource, RequestCheckDefinitionRun
from infrahub.core.constants import InfrahubKind
from infrahub.core.regeneration.definitions import GATHER_CHECK_DEFINITIONS, parse_check_definitions
from infrahub.core.regeneration.members import member_run_reason
from infrahub.core.regeneration.models import MemberRunReason, RegenerationReason, RegenerationTrigger
from infrahub.workflows.catalogue import REQUEST_CHECK_DEFINITION_RUN, TRIGGER_CHECK_DEFINITION_RUN

from ..models import LoadedDefinition
from .base import DefinitionSelectorBase

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence


class CheckSelector(DefinitionSelectorBase[CheckDefinitionModel, RequestCheckDefinitionRun]):
    """Selects the check definitions a merge affected, narrowed to the members whose data changed."""

    subscriber_kind = InfrahubKind.CHECKINSTANCE
    workflow = REQUEST_CHECK_DEFINITION_RUN
    full_regeneration_workflow = TRIGGER_CHECK_DEFINITION_RUN
    follows_repository_fallback = False
    subscriber_relationships = ("object", "subscriber_of_groups")

    def full_regeneration_parameters(self, *, target_branch: str) -> dict[str, Any]:
        return {"branch": target_branch, "source": CheckDefinitionRunSource.MERGE}

    def consolidate(self, requests: Sequence[RequestCheckDefinitionRun]) -> list[RequestCheckDefinitionRun]:
        """Merge the requests for the same check definition, joining their target members.

        An empty list means every member, so it covers any list of named members.
        """
        consolidated: dict[str, RequestCheckDefinitionRun] = {}
        for request in requests:
            merged = consolidated.get(request.check_definition_id)
            if merged is None:
                consolidated[request.check_definition_id] = request
                continue
            members = (
                []
                if not merged.target_members or not request.target_members
                else sorted({*merged.target_members, *request.target_members})
            )
            consolidated[request.check_definition_id] = merged.model_copy(update={"target_members": members})
        return list(consolidated.values())

    async def load_definitions(self, *, target_branch: str) -> list[LoadedDefinition[CheckDefinitionModel]]:
        """Load the check definitions that have a query; a definition without one is left out with one log line."""
        response = await self.client.execute_graphql(query=GATHER_CHECK_DEFINITIONS, branch_name=target_branch)
        loaded: list[LoadedDefinition[CheckDefinitionModel]] = []
        for definition in parse_check_definitions(response[InfrahubKind.CHECKDEFINITION]["edges"]):
            if not isinstance(definition, CheckDefinitionModel):
                self.log.info(f"Skipped the check definition {definition.definition_name} because it has no query")
                continue
            loaded.append(LoadedDefinition(definition=definition, group_id=definition.group_id))
        return loaded

    def _definition_triggers(self, definition: CheckDefinitionModel) -> Sequence[RegenerationTrigger]:
        if definition.fingerprint is not None:
            return ()
        return (
            RegenerationTrigger(
                code=RegenerationReason.DEFINITION_MISSING_FINGERPRINT,
                detail=(
                    f"{definition.definition_name}: the check definition has no fingerprint; "
                    f"running every member of this definition"
                ),
            ),
        )

    async def _fetch_member_ids(self, *, definition: CheckDefinitionModel, target_branch: str) -> list[str]:
        if definition.group_id is None:
            return []
        members_by_group = await CheckMemberLoader(client=self.client, branch=target_branch).load_group_members(
            group_ids=[definition.group_id]
        )
        if definition.group_id not in members_by_group:
            # A group deleted since the definitions were loaded fails only this definition, not the whole selection.
            self.log.warning(
                f"{definition.definition_name}: the target group {definition.group_id} does not exist on "
                f"branch {target_branch}; no member of this check definition runs"
            )
            return []
        return [member.member_id for member in members_by_group[definition.group_id]]

    def _should_render(
        self, *, subscriber_id: str | None, subscribed: bool, regenerate_all_members: bool, impacted: Collection[str]
    ) -> bool:
        return (
            member_run_reason(
                subscriber_id=subscriber_id,
                subscribed=subscribed,
                every_member=regenerate_all_members,
                impacted_ids=impacted,
            )
            is not MemberRunReason.NOT_IMPACTED
        )

    def _build_request(
        self, *, definition: CheckDefinitionModel, target_branch: str, members: list[str]
    ) -> RequestCheckDefinitionRun:
        return RequestCheckDefinitionRun(
            branch=target_branch,
            check_definition_id=definition.definition_id,
            repository_id=definition.repository_id,
            target_members=members,
            source=CheckDefinitionRunSource.MERGE,
        )

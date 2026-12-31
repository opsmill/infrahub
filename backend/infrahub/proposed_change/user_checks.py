"""Selection, cleanup and runs of the user checks of a proposed change."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from infrahub_sdk.protocols import CoreCheckDefinition, CoreProposedChange, CoreStandardCheck, CoreUserValidator

from infrahub.checks.instances import CheckInstanceDefinition, CheckInstanceSet
from infrahub.checks.models import CheckDefinitionModel, QuerylessCheckDefinition
from infrahub.checks.repository import load_repository_at_commit
from infrahub.core.constants import InfrahubKind, Severity, ValidatorConclusion, ValidatorState
from infrahub.core.regeneration.definitions import (
    GATHER_CHECK_DEFINITIONS,
    parse_check_definitions,
)
from infrahub.core.regeneration.member_selection import (
    EVERY_MEMBER_DETAIL,
    IMPACTED_DETAIL,
    NO_CHECK_INSTANCE_DETAIL,
    NO_SUBSCRIPTION_DETAIL,
    NOT_IMPACTED_DETAIL,
)
from infrahub.core.regeneration.members import member_run_reason
from infrahub.core.regeneration.models import (
    MemberDecision,
    MemberRunReason,
    MemberSelection,
    RegenerationReason,
    RegenerationTrigger,
)
from infrahub.core.timestamp import Timestamp
from infrahub.core.validators.checks_runner import complete_validator_as_failed, run_checks_until_drained
from infrahub.exceptions import ValidationError
from infrahub.git.models import UserCheckData, UserCheckValidation
from infrahub.proposed_change.constants import UNRESOLVED_CHECK_CONCLUSIONS, ProposedChangeState
from infrahub.proposed_change.models import (
    RequestProposedChangeUserChecks,
    RequestUserCheckDefinitionCheck,
    RequestUserCheckValidatorDeletion,
    UserCheckScope,
)
from infrahub.proposed_change.user_check_retry import UserCheckResultState, UserCheckRunPlan, UserCheckRunPlanner
from infrahub.validators.tasks import start_validator
from infrahub.workflows.catalogue import GIT_REPOSITORY_USER_CHECK_RUN, REQUEST_USER_CHECK_DEFINITION_CHECK

if TYPE_CHECKING:
    import logging
    from collections.abc import Collection, Coroutine, Mapping, Sequence
    from typing import Any

    from infrahub_sdk import InfrahubClient
    from infrahub_sdk.diff import NodeDiff
    from infrahub_sdk.node import InfrahubNode

    from infrahub.checks.instances import CheckInstanceSet, CheckInstanceStore
    from infrahub.checks.members import CheckMemberLoader, GroupMember
    from infrahub.context import InfrahubContext
    from infrahub.core.regeneration.member_selection import MemberSelector
    from infrahub.core.regeneration.models import DefinitionSelection, RegenerationDefinition
    from infrahub.graphql.analyzer import GraphQLQueryReport
    from infrahub.services.adapters.event import InfrahubEventService
    from infrahub.services.adapters.workflow import InfrahubWorkflow

type ProposedChangeCheckDefinitionModel = CheckDefinitionModel | QuerylessCheckDefinition

USER_CHECK_VALIDATION_LOCK_NAMESPACE = "user-check-validation"
NO_QUERY_DETAIL = "the check definition has no query"
NO_FINGERPRINT_DETAIL = "the check definition has no fingerprint"
NOT_SELECTED_DETAIL = "the branch changes nothing the check definition depends on"
MEMBERS_FIELD = "members"
PENDING_MESSAGE = "The check has not reported a result yet"


class DefinitionSelector(Protocol):
    def select(self, *, definition: RegenerationDefinition, query_kinds: set[str]) -> DefinitionSelection: ...


class QueryAnalyzer(Protocol):
    def analyze(self, *, query_payload: str, query_branch: str) -> GraphQLQueryReport: ...


@dataclass(frozen=True, kw_only=True)
class CheckDefinitionState:
    """The members of one check definition on the source branch, their check instances and the members the branch adds."""

    member_ids: list[str]
    instances: CheckInstanceSet
    added_member_ids: frozenset[str] = frozenset()


@dataclass(frozen=True, kw_only=True)
class SelectedCheckDefinition:
    definition: ProposedChangeCheckDefinitionModel
    reasons: list[RegenerationTrigger]
    scope: UserCheckScope | None = None
    """Set for a scoped run, which the user requested instead of the branch changes selecting it."""


@dataclass(frozen=True, kw_only=True)
class ValidatorDeletion:
    check_definition_id: str
    validator_id: str
    reason: str


@dataclass(frozen=True, kw_only=True)
class UserCheckPipelinePlan:
    """The check definitions for a proposed change to run, the validators to delete and the lines explaining the rest."""

    selected: list[SelectedCheckDefinition] = field(default_factory=list)
    deletions: list[ValidatorDeletion] = field(default_factory=list)
    not_run: list[str] = field(default_factory=list)
    """One task log line for each check definition that does not run."""


def definition_state_triggers(
    *, definition: ProposedChangeCheckDefinitionModel, state: CheckDefinitionState
) -> list[RegenerationTrigger]:
    """Return the triggers that select a check definition whatever the branch changes in the data it reads."""
    name = definition.definition_name
    triggers: list[RegenerationTrigger] = []
    if isinstance(definition, CheckDefinitionModel) and definition.fingerprint is None:
        triggers.append(
            RegenerationTrigger(
                code=RegenerationReason.DEFINITION_MISSING_FINGERPRINT,
                detail=f"The check definition {name} has no fingerprint, so every member runs",
            )
        )
    if definition.group_id is None:
        if state.instances.instance_id(None) is None:
            triggers.append(
                RegenerationTrigger(
                    code=RegenerationReason.MEMBERS_WITHOUT_CHECK_INSTANCE,
                    detail=f"The global check {name} has no check instance on this branch",
                )
            )
        return triggers

    without_instance = [member_id for member_id in state.member_ids if member_id not in state.instances.kept]
    without_subscription = [
        member_id
        for member_id in state.member_ids
        if member_id in state.instances.kept and not state.instances.kept[member_id].subscribed
    ]
    added = [member_id for member_id in state.member_ids if member_id in state.added_member_ids]
    if without_instance:
        triggers.append(
            RegenerationTrigger(
                code=RegenerationReason.MEMBERS_WITHOUT_CHECK_INSTANCE,
                detail=f"{_members_have(len(without_instance), name=name)} no check instance on this branch",
            )
        )
    if without_subscription:
        triggers.append(
            RegenerationTrigger(
                code=RegenerationReason.MEMBERS_WITHOUT_SUBSCRIPTION,
                detail=f"{_members_have(len(without_subscription), name=name)} a check instance without a subscription",
            )
        )
    if added:
        triggers.append(
            RegenerationTrigger(
                code=RegenerationReason.MEMBERS_ADDED_TO_TARGET_GROUP,
                detail=f"The branch adds {_count_members(len(added))} to the target group of {name}",
            )
        )
    return triggers


def _count_members(count: int) -> str:
    return f"{count} member" if count == 1 else f"{count} members"


def _members_have(count: int, *, name: str) -> str:
    return f"{_count_members(count)} of {name} {'has' if count == 1 else 'have'}"


class UserCheckPipelineSelector:
    """Choose the check definitions for a proposed change to run, and the validators of the others to delete."""

    def __init__(self, *, definition_selector: DefinitionSelector, query_analyzer: QueryAnalyzer, branch: str) -> None:
        self.definition_selector = definition_selector
        self.query_analyzer = query_analyzer
        self.branch = branch

    def select(
        self,
        *,
        definitions: Sequence[ProposedChangeCheckDefinitionModel],
        states: Mapping[str, CheckDefinitionState],
        validator_ids_by_definition: Mapping[str, Sequence[str]],
    ) -> UserCheckPipelinePlan:
        """Select each definition from the branch changes and its state; ``states`` is keyed by definition ID."""
        selected: list[SelectedCheckDefinition] = []
        deletions: list[ValidatorDeletion] = []
        not_run: list[str] = []
        for definition in definitions:
            reasons = self._reasons(definition=definition, state=states[definition.definition_id])
            if reasons is not None:
                selected.append(SelectedCheckDefinition(definition=definition, reasons=reasons))
                continue
            not_run.append(f"The check definition {definition.definition_name} did not run: {NOT_SELECTED_DETAIL}")
            deletions.extend(
                ValidatorDeletion(
                    check_definition_id=definition.definition_id, validator_id=validator_id, reason=NOT_SELECTED_DETAIL
                )
                for validator_id in validator_ids_by_definition.get(definition.definition_id, [])
            )

        known_ids = {definition.definition_id for definition in definitions}
        for definition_id, validator_ids in validator_ids_by_definition.items():
            if definition_id in known_ids:
                continue
            deletions.extend(
                ValidatorDeletion(
                    check_definition_id=definition_id,
                    validator_id=validator_id,
                    reason="the check definition no longer exists on the branch",
                )
                for validator_id in validator_ids
            )
        return UserCheckPipelinePlan(selected=selected, deletions=deletions, not_run=not_run)

    def _reasons(
        self, *, definition: ProposedChangeCheckDefinitionModel, state: CheckDefinitionState
    ) -> list[RegenerationTrigger] | None:
        """Return why the definition runs, or None when it does not."""
        if isinstance(definition, QuerylessCheckDefinition):
            return [
                RegenerationTrigger(
                    code=RegenerationReason.NO_QUERY,
                    detail=f"The check definition {definition.definition_name} has no query, so every member runs",
                )
            ]
        query_kinds = set(
            self.query_analyzer.analyze(
                query_payload=definition.query_payload, query_branch=self.branch
            ).impacted_models
        )
        selection = self.definition_selector.select(definition=definition, query_kinds=query_kinds)
        state_triggers = definition_state_triggers(definition=definition, state=state)
        if not selection.selected and not state_triggers:
            return None
        return [*selection.reasons, *state_triggers]


def groups_with_member_changes(diff_summary: Sequence[NodeDiff], group_ids: Collection[str]) -> set[str]:
    """Return the groups among ``group_ids`` whose members the branch changes."""
    wanted = set(group_ids)
    return {
        node["id"]
        for node in diff_summary
        if node["id"] in wanted and any(element["name"] == MEMBERS_FIELD for element in node["elements"])
    }


class TargetGroupAdditionReader:
    """Find the members that the source branch adds to target groups, by comparing them with the destination branch."""

    def __init__(self, *, destination_member_loader: CheckMemberLoader) -> None:
        self.destination_member_loader = destination_member_loader

    async def added_members(
        self, *, members_by_group: Mapping[str, Sequence[GroupMember]], diff_summary: Sequence[NodeDiff]
    ) -> dict[str, frozenset[str]]:
        """Return the added member IDs of each group whose members the branch changes, in one read."""
        changed = groups_with_member_changes(diff_summary=diff_summary, group_ids=members_by_group.keys())
        if not changed:
            return {}
        destination = await self.destination_member_loader.load_group_members(group_ids=changed)
        added: dict[str, frozenset[str]] = {}
        for group_id in changed:
            destination_ids = {member.member_id for member in destination.get(group_id, [])}
            added[group_id] = frozenset(
                member.member_id for member in members_by_group[group_id] if member.member_id not in destination_ids
            )
        return added


def _every_member_decisions(*, member_ids: Sequence[str], instances: CheckInstanceSet, detail: str) -> MemberSelection:
    decisions: list[MemberDecision] = []
    for member_id in member_ids:
        instance = instances.kept.get(member_id)
        member_reason = member_run_reason(
            subscriber_id=instance.instance_id if instance else None,
            subscribed=instance.subscribed if instance else False,
            every_member=True,
            impacted_ids=(),
        )
        decisions.append(
            MemberDecision(
                member_id=member_id,
                runs=True,
                reason=member_reason,
                detail=detail if member_reason is MemberRunReason.EVERY_MEMBER else _detail_of(member_reason),
            )
        )
    return MemberSelection(decisions=decisions)


def _detail_of(reason: MemberRunReason) -> str:
    return {
        MemberRunReason.NO_CHECK_INSTANCE: NO_CHECK_INSTANCE_DETAIL,
        MemberRunReason.NO_SUBSCRIPTION: NO_SUBSCRIPTION_DETAIL,
    }[reason]


class UserCheckMemberPlanner:
    """Decide which members of one check definition run in a proposed change, and why.

    For a global check, the one decision carries the check definition ID as its member ID.
    """

    def __init__(
        self,
        *,
        definition_selector: DefinitionSelector,
        member_selector: MemberSelector,
        query_analyzer: QueryAnalyzer,
        diff_summary: list[NodeDiff],
        branch: str,
    ) -> None:
        self.definition_selector = definition_selector
        self.member_selector = member_selector
        self.query_analyzer = query_analyzer
        self.diff_summary = diff_summary
        self.branch = branch

    async def plan(
        self,
        *,
        definition: ProposedChangeCheckDefinitionModel,
        member_ids: Sequence[str],
        instances: CheckInstanceSet,
        added_member_ids: Collection[str],
    ) -> MemberSelection:
        run_ids = [definition.definition_id] if definition.group_id is None else list(member_ids)
        if isinstance(definition, QuerylessCheckDefinition):
            return self._every_member(
                definition=definition, member_ids=run_ids, instances=instances, detail=NO_QUERY_DETAIL
            )
        if definition.fingerprint is None:
            return self._every_member(
                definition=definition, member_ids=run_ids, instances=instances, detail=NO_FINGERPRINT_DETAIL
            )

        query_report = self.query_analyzer.analyze(query_payload=definition.query_payload, query_branch=self.branch)
        selection = self.definition_selector.select(
            definition=definition, query_kinds=set(query_report.impacted_models)
        )
        if definition.group_id is None:
            return MemberSelection(
                decisions=[_global_decision(definition=definition, selection=selection, instances=instances)]
            )
        return await self.member_selector.select(
            definition_selection=selection,
            diff_summary=self.diff_summary,
            query_branch=self.branch,
            subscriber_kind=InfrahubKind.CHECKINSTANCE,
            query_report=query_report,
            subscriber_ids_by_member=instances.subscriber_ids_by_member,
            subscribed_ids=instances.subscribed_ids,
            member_ids=list(member_ids),
            added_member_ids=added_member_ids,
        )

    @staticmethod
    def _every_member(
        *,
        definition: ProposedChangeCheckDefinitionModel,
        member_ids: Sequence[str],
        instances: CheckInstanceSet,
        detail: str,
    ) -> MemberSelection:
        if definition.group_id is None:
            reason = (
                MemberRunReason.EVERY_MEMBER
                if instances.instance_id(None) is not None
                else MemberRunReason.NO_CHECK_INSTANCE
            )
            return MemberSelection(
                decisions=[
                    MemberDecision(
                        member_id=definition.definition_id,
                        runs=True,
                        reason=reason,
                        detail=detail if reason is MemberRunReason.EVERY_MEMBER else NO_CHECK_INSTANCE_DETAIL,
                    )
                ]
            )
        return _every_member_decisions(member_ids=member_ids, instances=instances, detail=detail)


def _global_decision(
    *, definition: CheckDefinitionModel, selection: DefinitionSelection, instances: CheckInstanceSet
) -> MemberDecision:
    if instances.instance_id(None) is None:
        reason, detail = MemberRunReason.NO_CHECK_INSTANCE, NO_CHECK_INSTANCE_DETAIL
    elif selection.every_member:
        reason, detail = MemberRunReason.EVERY_MEMBER, EVERY_MEMBER_DETAIL
    elif selection.selected:
        reason, detail = MemberRunReason.IMPACTED, IMPACTED_DETAIL
    else:
        reason, detail = MemberRunReason.NOT_IMPACTED, NOT_IMPACTED_DETAIL
    return MemberDecision(
        member_id=definition.definition_id,
        runs=reason is not MemberRunReason.NOT_IMPACTED,
        reason=reason,
        detail=detail,
    )


def describe_member_decisions(decisions: Sequence[MemberDecision]) -> str:
    """Render the decisions as one task log line, for example ``1 member ran: impacted by the change. 3 did not run: not impacted``."""
    ran = [decision for decision in decisions if decision.runs]
    skipped = [decision for decision in decisions if not decision.runs]
    line = _describe_group(decisions=ran, head=f"{_count_members(len(ran))} ran")
    if skipped:
        line = f"{line}. {_describe_group(decisions=skipped, head=f'{len(skipped)} did not run')}"
    return line


def _describe_group(*, decisions: Sequence[MemberDecision], head: str) -> str:
    counts = Counter(decision.detail for decision in decisions)
    if not counts:
        return head
    if len(counts) == 1:
        return f"{head}: {next(iter(counts))}"
    return f"{head}: {', '.join(f'{count} {detail}' for detail, count in counts.items())}"


@dataclass(frozen=True, kw_only=True)
class StoredResult:
    """A result of a user validator, as the cleanup reads it."""

    result_id: str
    name: str
    check_instance_id: str | None


@dataclass(frozen=True, kw_only=True)
class PendingResult:
    """The result of a member whose check is about to run, stored as unknown until the check writes its outcome."""

    name: str
    check_instance_id: str


@dataclass(frozen=True, kw_only=True)
class ResultDeletion:
    result_id: str
    name: str
    reason: str


def select_result_deletions(
    *, results: Sequence[StoredResult], running_ids: Collection[str], current_instance_ids: Collection[str]
) -> list[ResultDeletion]:
    """Keep one result for each check instance that runs and delete every other result.

    A result without a check instance ID belongs to no check that runs, which stores a new result.
    ``current_instance_ids`` holds the check instances of every current member, to tell a member that was not selected
    from one that left the target group.
    """
    deletions: list[ResultDeletion] = []
    claimed: set[str] = set()
    for result in sorted(results, key=lambda result: result.result_id):
        instance_id = result.check_instance_id
        reason = (
            "it has no check instance"
            if instance_id is None
            else _linked_result_reason(
                instance_id=instance_id,
                running_ids=running_ids,
                claimed=claimed,
                current_instance_ids=current_instance_ids,
            )
        )
        if reason is not None:
            deletions.append(ResultDeletion(result_id=result.result_id, name=result.name, reason=reason))
        elif instance_id is not None:
            claimed.add(instance_id)
    return deletions


def _linked_result_reason(
    *, instance_id: str, running_ids: Collection[str], claimed: set[str], current_instance_ids: Collection[str]
) -> str | None:
    if instance_id in running_ids:
        return "its check already has a result" if instance_id in claimed else None
    if instance_id in current_instance_ids:
        return "its member was not selected"
    return "its member is no longer in the target group"


class UserValidatorStore:
    """Finds, starts and deletes the user validators of a proposed change, and cleans up their results."""

    def __init__(
        self, *, client: InfrahubClient, context: InfrahubContext, log: logging.Logger | logging.LoggerAdapter
    ) -> None:
        self.client = client
        self.context = context
        self.log = log

    async def find(self, *, proposed_change_id: str, check_definition_id: str) -> CoreUserValidator | None:
        validators = await self.client.filters(
            kind=CoreUserValidator,
            proposed_change__ids=[proposed_change_id],
            check_definition__ids=[check_definition_id],
        )
        return validators[0] if validators else None

    async def start(
        self,
        *,
        previous: CoreUserValidator | None,
        definition: ProposedChangeCheckDefinitionModel,
        proposed_change_id: str,
    ) -> CoreUserValidator:
        return await start_validator(
            client=self.client,
            validator=previous,
            validator_type=CoreUserValidator,
            proposed_change=proposed_change_id,
            data={
                "label": f"Check: {definition.definition_name}",
                "repository": definition.repository_id,
                "check_definition": definition.definition_id,
            },
            context=self.context,
        )

    async def delete(self, *, validator_id: str, check_definition_id: str, reason: str) -> None:
        """Delete the validator, whose results the deletion cascades to; a validator already gone is not an error."""
        validators = await self.client.filters(kind=CoreUserValidator, ids=[validator_id])
        if not validators:
            self.log.info(
                f"The validator {validator_id} of the check definition {check_definition_id} was already deleted"
            )
            return
        await validators[0].delete()
        self.log.info(
            f"Deleted the validator {validator_id} of the check definition {check_definition_id} and its results: {reason}"
        )

    async def load_results(self, *, validator_id: str) -> list[CoreStandardCheck]:
        return await self.client.filters(kind=CoreStandardCheck, validator__ids=[validator_id], populate_store=False)

    async def mark_pending(
        self,
        *,
        validator_id: str,
        repository_id: str,
        stored: Sequence[CoreStandardCheck],
        pending: Sequence[PendingResult],
    ) -> None:
        """Store an unknown result for each member that is about to run, so that a run that never starts stays findable.

        A result that the member already has is updated; the others are created. A scoped run deletes nothing, so a
        member whose check never writes an outcome would otherwise keep an earlier success.
        """
        stored_by_instance: dict[str, CoreStandardCheck] = {}
        for result in sorted(stored, key=lambda result: result.id):
            if instance_id := result.check_instance_id.value:
                stored_by_instance.setdefault(instance_id, result)
        batch = await self.client.create_batch()
        run_at = Timestamp().to_string()
        for item in pending:
            result = stored_by_instance.get(item.check_instance_id)
            if result is None:
                result = await self.client.create(
                    kind=CoreStandardCheck,
                    data={
                        "name": item.name,
                        "origin": repository_id,
                        "kind": "CheckDefinition",
                        "validator": validator_id,
                        "created_at": run_at,
                        "message": PENDING_MESSAGE,
                        "conclusion": ValidatorConclusion.UNKNOWN.value,
                        "severity": Severity.INFO.value,
                        "check_instance_id": item.check_instance_id,
                    },
                )
            else:
                result.conclusion.value = ValidatorConclusion.UNKNOWN.value
                result.severity.value = Severity.INFO.value
                result.message.value = PENDING_MESSAGE
            batch.add(task=result.save)
        async for _ in batch.execute():
            pass

    async def delete_results(self, *, deletions: Sequence[ResultDeletion]) -> None:
        """Delete the results the run does not keep, in one batch."""
        if not deletions:
            return
        batch = await self.client.create_batch()
        for deletion in deletions:
            batch.add(task=self.client.delete, kind=CoreStandardCheck, id=deletion.result_id)
        async for _ in batch.execute():
            pass
        for deletion in deletions:
            self.log.info(f"Deleted the result {deletion.name!r}: {deletion.reason}")


def _result_state(result: CoreStandardCheck) -> UserCheckResultState:
    return UserCheckResultState(
        result_id=result.id,
        check_instance_id=result.check_instance_id.value or None,
        conclusion=result.conclusion.value,
    )


def _pending_results(
    *,
    definition: ProposedChangeCheckDefinitionModel,
    running: Sequence[GroupMember],
    instance_ids: Mapping[str | None, str],
) -> list[PendingResult]:
    if definition.group_id is None:
        return [PendingResult(name=definition.definition_name, check_instance_id=instance_ids[None])]
    return [
        PendingResult(name=member.display_label, check_instance_id=instance_ids[member.member_id]) for member in running
    ]


def stored_result(result: CoreStandardCheck) -> StoredResult:
    return StoredResult(
        result_id=result.id, name=result.name.value or "", check_instance_id=result.check_instance_id.value or None
    )


class UserCheckDefinitionValidation:
    """Runs the selected members of one check definition in a proposed change, keeping only their results."""

    def __init__(
        self,
        *,
        client: InfrahubClient,
        workflow: InfrahubWorkflow,
        context: InfrahubContext,
        event_service: InfrahubEventService,
        validators: UserValidatorStore,
        instance_store: CheckInstanceStore,
        member_loader: CheckMemberLoader,
        addition_reader: TargetGroupAdditionReader,
        member_planner: UserCheckMemberPlanner,
        diff_summary: list[NodeDiff],
        log: logging.Logger | logging.LoggerAdapter,
    ) -> None:
        self.client = client
        self.workflow = workflow
        self.context = context
        self.event_service = event_service
        self.validators = validators
        self.instance_store = instance_store
        self.member_loader = member_loader
        self.addition_reader = addition_reader
        self.member_planner = member_planner
        self.diff_summary = diff_summary
        self.log = log

    async def validate(self, model: RequestUserCheckDefinitionCheck) -> None:
        """Run the selected members of the definition, or delete its validator when no member runs.

        When the members cannot be selected, the validator completes as failed, created if there is none, and no
        validator, result or check instance is deleted.

        Raises:
            TargetGroupNotFoundError: when the target group does not exist on the branch.

        """
        definition = model.check_definition
        for reason in model.selection_reasons:
            self.log.info(reason.detail)

        previous = await self.validators.find(
            proposed_change_id=model.proposed_change, check_definition_id=definition.definition_id
        )
        if model.scope is not None:
            await self._validate_scoped(model=model, scope=model.scope, previous=previous)
            return
        try:
            members, selection = await self._select_members(definition=definition)
        # The selection reads through the API and the database and analyzes the query, so no narrower type covers it.
        except Exception:
            self.log.exception(f"The members of {definition.definition_name} could not be selected")
            await self._fail_without_run(previous=previous, model=model)
            raise
        self.log.info(describe_member_decisions(selection.decisions))

        decisions = [decision for decision in selection.decisions if decision.runs]
        if not decisions:
            if previous is not None:
                await self.validators.delete(
                    validator_id=previous.id,
                    check_definition_id=definition.definition_id,
                    reason=f"no member of {definition.definition_name} runs",
                )
            return

        validator = await self.validators.start(
            previous=previous, definition=definition, proposed_change_id=model.proposed_change
        )
        try:
            checks = await self._prepare_checks(
                model=model,
                validator_id=validator.id,
                decisions=decisions,
                members=members,
            )
        # The steps read and write through the API and run the parameter extraction, so no narrower type covers them.
        except Exception:
            self.log.exception(f"The checks of {definition.definition_name} could not start")
            await self._fail_validator(validator=validator, proposed_change_id=model.proposed_change)
            raise
        await run_checks_until_drained(
            checks=self._executions(checks=checks),
            validator=validator,
            context=self.context,
            event_service=self.event_service,
            proposed_change_id=model.proposed_change,
        )

    async def _load_state(
        self, *, definition: ProposedChangeCheckDefinitionModel, with_added_members: bool = True
    ) -> tuple[list[GroupMember], CheckInstanceSet, frozenset[str]]:
        """Return the members of the target group, the check instances of the definition and the members the branch adds.

        The members that the branch adds come from a read of the destination branch, which only the selection of
        members by the branch changes needs.
        """
        loaded = await self.instance_store.load(definition_ids=[definition.definition_id])
        instances = loaded[definition.definition_id]
        members: list[GroupMember] = []
        added_member_ids: frozenset[str] = frozenset()
        if definition.group_id is not None:
            members = await self.member_loader.load_target_group_members(group_id=definition.group_id)
            if with_added_members:
                added = await self.addition_reader.added_members(
                    members_by_group={definition.group_id: members}, diff_summary=self.diff_summary
                )
                added_member_ids = added.get(definition.group_id, frozenset())
        return members, instances, added_member_ids

    async def _select_members(
        self, *, definition: ProposedChangeCheckDefinitionModel
    ) -> tuple[list[GroupMember], MemberSelection]:
        members, instances, added_member_ids = await self._load_state(definition=definition)
        selection = await self.member_planner.plan(
            definition=definition,
            member_ids=[member.member_id for member in members],
            instances=instances,
            added_member_ids=added_member_ids,
        )
        return members, selection

    async def _validate_scoped(
        self, *, model: RequestUserCheckDefinitionCheck, scope: UserCheckScope, previous: CoreUserValidator | None
    ) -> None:
        """Run only the members that the scope covers, and delete no result, check instance or validator.

        The run changes nothing before it is accepted: a refusal or a failure to plan leaves the validator as it was.

        Raises:
            ValidationError: when the proposed change is not open, the validator is missing, is not the requested one,
                is still running, or when no member of the scope can run.

        """
        definition = model.check_definition
        proposed_change = await self.client.get(kind=CoreProposedChange, id=model.proposed_change)
        ProposedChangeState(proposed_change.state.value).validate_state_check_run()
        validator = self._require_finished_validator(previous=previous, scope=scope, definition=definition)
        stored = await self.validators.load_results(validator_id=validator.id)
        selects_by_branch = scope.check_ids is None and not scope.retry_failed_only
        members, instances, added_member_ids = await self._load_state(
            definition=definition, with_added_members=selects_by_branch
        )
        planner = UserCheckRunPlanner(
            definition_name=definition.definition_name,
            targeted=definition.group_id is not None,
            member_ids=[member.member_id for member in members]
            if definition.group_id is not None
            else [definition.definition_id],
            instances=instances,
            results=[_result_state(result) for result in stored],
            validator_failed=validator.conclusion.value == ValidatorConclusion.FAILURE.value,
        )
        if scope.check_ids is not None:
            plan = planner.plan_requested(
                requested=self._requested_results(scope=scope, stored=stored), failed_only=scope.retry_failed_only
            )
        elif scope.retry_failed_only:
            plan = planner.plan_failed()
        else:
            selection = await self.member_planner.plan(
                definition=definition,
                member_ids=[member.member_id for member in members],
                instances=instances,
                added_member_ids=added_member_ids,
            )
            plan = planner.plan_selected(selection=selection)
        self.log.info(describe_member_decisions(plan.decisions))

        await self._run_scoped_members(
            model=model, validator=validator, planner=planner, plan=plan, members=members, stored=stored
        )

    @staticmethod
    def _require_finished_validator(
        *,
        previous: CoreUserValidator | None,
        scope: UserCheckScope,
        definition: ProposedChangeCheckDefinitionModel,
    ) -> CoreUserValidator:
        if previous is None:
            raise ValidationError(
                f"No user checks of {definition.definition_name} ran in this proposed change. "
                "Run the user checks again."
            )
        if scope.validator_id is not None and previous.id != scope.validator_id:
            raise ValidationError("The user validator does not belong to this proposed change and definition.")
        if previous.state.value != ValidatorState.COMPLETED.value:
            raise ValidationError(
                f"The previous user checks of {definition.definition_name} did not complete. Run the user checks again."
            )
        return previous

    @staticmethod
    def _requested_results(*, scope: UserCheckScope, stored: Sequence[CoreStandardCheck]) -> list[UserCheckResultState]:
        requested_ids = set(scope.check_ids or [])
        requested = [_result_state(result) for result in stored if result.id in requested_ids]
        if {result.result_id for result in requested} != requested_ids:
            raise ValidationError(
                "The selected user checks no longer belong to this validator. Refresh the checks view."
            )
        return requested

    async def _run_scoped_members(
        self,
        *,
        model: RequestUserCheckDefinitionCheck,
        validator: CoreUserValidator,
        planner: UserCheckRunPlanner,
        plan: UserCheckRunPlan,
        members: Sequence[GroupMember],
        stored: Sequence[CoreStandardCheck],
    ) -> None:
        definition = model.check_definition
        started = await self.validators.start(
            previous=validator, definition=definition, proposed_change_id=model.proposed_change
        )
        try:
            checks = await self._prepare_checks(
                model=model,
                validator_id=started.id,
                decisions=plan.decisions,
                members=members,
                scoped_results=stored,
            )
        # The steps read and write through the API and run the parameter extraction, so no narrower type covers them.
        except Exception:
            self.log.exception(f"The checks of {definition.definition_name} could not start")
            await self._fail_validator(validator=started, proposed_change_id=model.proposed_change)
            raise
        # A planned member whose node no longer exists does not run, so the answer comes from the checks that do.
        keeps_failure = planner.keeps_failure(
            plan=plan, running_instance_ids={check.check_instance_id for check in checks}
        )
        if keeps_failure:
            self.log.info("The validator stays failed: a failed result that this run does not run remains")
        await run_checks_until_drained(
            checks=self._executions(checks=checks),
            validator=started,
            context=self.context,
            event_service=self.event_service,
            proposed_change_id=model.proposed_change,
            keeps_failure=keeps_failure,
        )

    async def _fail_without_run(
        self, *, previous: CoreUserValidator | None, model: RequestUserCheckDefinitionCheck
    ) -> None:
        """Start the validator and complete it as failed, so that an earlier success does not let the change merge."""
        try:
            validator = await self.validators.start(
                previous=previous, definition=model.check_definition, proposed_change_id=model.proposed_change
            )
        # The save goes through the API and the event through the configured event adapter, whose errors are not knowable.
        except Exception:
            self.log.exception(f"Failed to start the validator of {model.check_definition.definition_name}")
            return
        await self._fail_validator(validator=validator, proposed_change_id=model.proposed_change)

    async def _prepare_checks(
        self,
        *,
        model: RequestUserCheckDefinitionCheck,
        validator_id: str,
        decisions: Sequence[MemberDecision],
        members: Sequence[GroupMember],
        scoped_results: Sequence[CoreStandardCheck] | None = None,
    ) -> list[UserCheckData]:
        """Load the running members, write their instances, reconcile the results, and build the member checks.

        A full run deletes the results it does not keep. A scoped run passes the stored results, deletes none of them
        and stores an unknown result for each member that runs.
        """
        definition = model.check_definition
        stored_definition = await self.client.get(
            kind=CoreCheckDefinition, id=definition.definition_id, branch=model.source_branch
        )
        parameters = stored_definition.parameters.value or {}
        running_ids = {decision.member_id for decision in decisions}
        running = [member for member in members if member.member_id in running_ids]
        nodes: dict[str, InfrahubNode] = {}
        if definition.group_id is not None:
            nodes = await self.member_loader.load_member_nodes(members=running, parameters=parameters)
            for member in running:
                if member.member_id not in nodes:
                    self.log.warning(f"{member.member_id} of {definition.definition_name} no longer exists")
            # A member deleted since the group was read does not run, so its earlier result is deleted below.
            running = [member for member in running if member.member_id in nodes]
        written = await self.instance_store.write(
            definition=CheckInstanceDefinition(
                definition_id=definition.definition_id,
                definition_name=definition.definition_name,
                targeted=definition.group_id is not None,
            ),
            members=running,
            current_member_ids=None,
        )
        instance_ids = {member_id: instance.instance_id for member_id, instance in written.kept.items()}
        if scoped_results is None:
            await self._clean_up_results(
                validator_id=validator_id,
                definition=definition,
                running=running,
                instance_ids=instance_ids,
                current_member_ids={member.member_id for member in members},
            )
        else:
            await self.validators.mark_pending(
                validator_id=validator_id,
                repository_id=definition.repository_id,
                stored=scoped_results,
                pending=_pending_results(definition=definition, running=running, instance_ids=instance_ids),
            )

        return await self._build_checks(
            model=model,
            validator_id=validator_id,
            decisions=decisions,
            stored_definition=stored_definition,
            running=running,
            nodes=nodes,
            instance_ids=instance_ids,
        )

    async def _fail_validator(self, *, validator: CoreUserValidator, proposed_change_id: str) -> None:
        """Complete the validator as failed, logging a failure to do so so that it does not replace the error in flight."""
        try:
            await complete_validator_as_failed(
                validator=validator,
                context=self.context,
                event_service=self.event_service,
                proposed_change_id=proposed_change_id,
            )
        # The save goes through the API and the event through the configured event adapter, whose errors are not knowable.
        except Exception:
            self.log.exception(f"Failed to complete the validator {validator.id} as failed")

    async def _clean_up_results(
        self,
        *,
        validator_id: str,
        definition: ProposedChangeCheckDefinitionModel,
        running: Sequence[GroupMember],
        instance_ids: Mapping[str | None, str],
        current_member_ids: Collection[str],
    ) -> None:
        if definition.group_id is None:
            running_ids = [instance_ids[None]]
        else:
            running_ids = [instance_ids[member.member_id] for member in running]
        results = await self.validators.load_results(validator_id=validator_id)
        deletions = select_result_deletions(
            results=[stored_result(result) for result in results],
            running_ids=running_ids,
            current_instance_ids={
                instance_id for member_id, instance_id in instance_ids.items() if member_id in current_member_ids
            },
        )
        await self.validators.delete_results(deletions=deletions)

    async def _build_checks(
        self,
        *,
        model: RequestUserCheckDefinitionCheck,
        validator_id: str,
        decisions: Sequence[MemberDecision],
        stored_definition: CoreCheckDefinition,
        running: Sequence[GroupMember],
        nodes: Mapping[str, InfrahubNode],
        instance_ids: Mapping[str | None, str],
    ) -> list[UserCheckData]:
        definition = model.check_definition
        repository = await load_repository_at_commit(
            client=self.client, repository_id=definition.repository_id, branch=model.source_branch
        )
        validation = UserCheckValidation(proposed_change_id=model.proposed_change, validator_id=validator_id)
        reasons = {decision.member_id: decision.reason for decision in decisions}

        def build(name: str, variables: dict, check_instance_id: str, reason: MemberRunReason) -> UserCheckData:
            return UserCheckData(
                validation=validation,
                check_definition_id=definition.definition_id,
                commit=repository.commit,
                repository_id=repository.repository_id,
                repository_name=repository.name,
                repository_kind=repository.kind,
                branch_name=model.source_branch,
                file_path=stored_definition.file_path.value,
                class_name=stored_definition.class_name.value,
                timeout=stored_definition.timeout.value,
                name=name,
                variables=variables,
                check_instance_id=check_instance_id,
                run_reason=reason,
            )

        if definition.group_id is None:
            return [
                build(
                    name=definition.definition_name,
                    variables={},
                    check_instance_id=instance_ids[None],
                    reason=reasons[definition.definition_id],
                )
            ]

        parameters = stored_definition.parameters.value or {}
        return [
            build(
                name=member.display_label,
                variables=await nodes[member.member_id].extract(params=parameters),
                check_instance_id=instance_ids[member.member_id],
                reason=reasons[member.member_id],
            )
            for member in running
        ]

    def _executions(self, *, checks: Sequence[UserCheckData]) -> list[Coroutine[Any, None, ValidatorConclusion]]:
        return [
            self.workflow.execute_workflow(
                workflow=GIT_REPOSITORY_USER_CHECK_RUN,
                context=self.context,
                parameters={"model": check},
                expected_return=ValidatorConclusion,
            )
            for check in checks
        ]


class UserCheckPipeline:
    """Selects the check definitions of a proposed change and submits a run or a validator deletion for each."""

    def __init__(
        self,
        *,
        client: InfrahubClient,
        workflow: InfrahubWorkflow,
        context: InfrahubContext,
        member_loader: CheckMemberLoader,
        instance_store: CheckInstanceStore,
        addition_reader: TargetGroupAdditionReader,
        selector: UserCheckPipelineSelector,
        diff_summary: list[NodeDiff],
        log: logging.Logger | logging.LoggerAdapter,
    ) -> None:
        self.client = client
        self.workflow = workflow
        self.context = context
        self.member_loader = member_loader
        self.instance_store = instance_store
        self.addition_reader = addition_reader
        self.selector = selector
        self.diff_summary = diff_summary
        self.log = log

    async def run(self, *, model: RequestProposedChangeUserChecks) -> None:
        """Select the check definitions from the branch changes and submit a run or a validator deletion for each."""
        plan = await self._plan(model=model)

        for line in plan.not_run:
            self.log.info(line)
        for selected in plan.selected:
            for reason in selected.reasons:
                self.log.info(reason.detail)
            await self._submit(
                request=RequestUserCheckDefinitionCheck(
                    proposed_change=model.proposed_change,
                    source_branch=model.source_branch,
                    source_branch_sync_with_git=model.source_branch_sync_with_git,
                    destination_branch=model.destination_branch,
                    branch_diff=model.branch_diff,
                    check_definition=selected.definition,
                    selection_reasons=selected.reasons,
                    scope=selected.scope,
                )
            )
        for deletion in plan.deletions:
            self.log.info(f"The validator {deletion.validator_id} will be deleted: {deletion.reason}")
            await self._submit(
                request=RequestUserCheckValidatorDeletion(
                    check_definition_id=deletion.check_definition_id,
                    validator_id=deletion.validator_id,
                    proposed_change=model.proposed_change,
                    source_branch=model.source_branch,
                )
            )

    async def _plan(self, *, model: RequestProposedChangeUserChecks) -> UserCheckPipelinePlan:
        if model.scope is not None:
            return await self._plan_scoped(model=model, scope=model.scope)
        definitions = await self._load_definitions(branch=model.source_branch)
        group_ids = {definition.group_id for definition in definitions if definition.group_id is not None}
        members_by_group = await self.member_loader.load_group_members(group_ids=group_ids)
        instances = await self.instance_store.load(
            definition_ids=[definition.definition_id for definition in definitions]
        )
        added_by_group = await self.addition_reader.added_members(
            members_by_group=members_by_group, diff_summary=self.diff_summary
        )
        states = {
            definition.definition_id: CheckDefinitionState(
                member_ids=[member.member_id for member in members_by_group.get(definition.group_id or "", [])],
                instances=instances[definition.definition_id],
                added_member_ids=added_by_group.get(definition.group_id or "", frozenset()),
            )
            for definition in definitions
        }
        validators = await self.client.filters(kind=CoreUserValidator, proposed_change__ids=[model.proposed_change])
        validator_ids_by_definition: dict[str, list[str]] = defaultdict(list)
        for validator in validators:
            if validator.check_definition.id is not None:
                validator_ids_by_definition[validator.check_definition.id].append(validator.id)
        return self.selector.select(
            definitions=definitions, states=states, validator_ids_by_definition=validator_ids_by_definition
        )

    async def _plan_scoped(
        self, *, model: RequestProposedChangeUserChecks, scope: UserCheckScope
    ) -> UserCheckPipelinePlan:
        """Select the check definitions of the validators that the scope names, or of those with an unresolved result.

        What the branch changes does not select a definition here, and no validator is deleted.

        Raises:
            ValidationError: when the validator is not a user validator of the proposed change, or when no validator
                has a failed result to run again.

        """
        validators = await self.client.filters(kind=CoreUserValidator, proposed_change__ids=[model.proposed_change])
        if scope.validator_id is not None:
            targets = [validator for validator in validators if validator.id == scope.validator_id]
            if not targets:
                raise ValidationError("The user validator does not belong to this proposed change.")
        else:
            with_failures = await self._validators_with_unresolved_results(validators=validators)
            targets = [
                validator for validator in with_failures if validator.state.value == ValidatorState.COMPLETED.value
            ]
            for validator in with_failures:
                if validator not in targets:
                    self.log.info(f"The validator {validator.id} does not run again: it has not completed")
            if not targets:
                raise ValidationError(
                    "No failed user check was found in this proposed change. Run the user checks again."
                    if not with_failures
                    else "The user validators with a failed check have not completed. Run the failed checks again when they have."
                )

        definitions = {
            definition.definition_id: definition
            for definition in await self._load_definitions(branch=model.source_branch)
        }
        selected: list[SelectedCheckDefinition] = []
        not_run: list[str] = []
        for validator in targets:
            definition = definitions.get(validator.check_definition.id or "")
            if definition is None:
                not_run.append(
                    f"The validator {validator.id} did not run again: its check definition no longer exists on the branch"
                )
                continue
            self.log.info(f"The check definition {definition.definition_name} runs again because a user asked for it")
            selected.append(
                SelectedCheckDefinition(
                    definition=definition, reasons=[], scope=scope.model_copy(update={"validator_id": validator.id})
                )
            )
        return UserCheckPipelinePlan(selected=selected, not_run=not_run)

    async def _validators_with_unresolved_results(
        self, *, validators: Sequence[CoreUserValidator]
    ) -> list[CoreUserValidator]:
        if not validators:
            return []
        unresolved = await self.client.filters(
            kind=CoreStandardCheck,
            validator__ids=[validator.id for validator in validators],
            conclusion__values=list(UNRESOLVED_CHECK_CONCLUSIONS),
            exclude=["message"],
            populate_store=False,
        )
        validator_ids = {result.validator.id for result in unresolved}
        return [validator for validator in validators if validator.id in validator_ids]

    async def _load_definitions(self, *, branch: str) -> list[ProposedChangeCheckDefinitionModel]:
        response = await self.client.execute_graphql(query=GATHER_CHECK_DEFINITIONS, branch_name=branch)
        definitions = parse_check_definitions(definitions=response[InfrahubKind.CHECKDEFINITION]["edges"])
        return sorted(definitions, key=lambda definition: definition.definition_name)

    async def _submit(self, *, request: RequestUserCheckDefinitionCheck | RequestUserCheckValidatorDeletion) -> None:
        await self.workflow.submit_workflow(
            workflow=REQUEST_USER_CHECK_DEFINITION_CHECK, context=self.context, parameters={"model": request}
        )

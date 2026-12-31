from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub import config
from infrahub.core import registry
from infrahub.core.constants import MutationAction
from infrahub.core.merge.recompute_coalescing import (
    CoalescedRecomputeBuilder,
    CoalescedRecomputeSubmitter,
    MergeChange,
    MergeRecomputeCoordinator,
)
from infrahub.core.timestamp import current_timestamp
from infrahub.events.branch_action import BranchMergedEvent
from infrahub.events.constants import NodeMutationOrigin
from infrahub.events.models import EventMeta, InfrahubEvent
from infrahub.events.node_action import get_node_event
from infrahub.events.schema_action import SchemaUpdatedEvent, build_changed_elements_payload
from infrahub.log import get_logger
from infrahub.utils import log_exception_guard
from infrahub.workflows.catalogue import (
    BRANCH_CANCEL_PROPOSED_CHANGES,
    BRANCH_DELETE,
    BRANCH_MERGE_POST_PROCESS,
    IPAM_RECONCILIATION,
)
from infrahub.workflows.constants import WorkflowPriority, WorkflowTag

if TYPE_CHECKING:
    from collections.abc import Sequence

    from infrahub.context import InfrahubContext
    from infrahub.core.branch import Branch
    from infrahub.core.changelog.models import NodeChangelog
    from infrahub.core.constants import DiffAction
    from infrahub.core.diff.ipam_diff_parser import IpamNodeDetails
    from infrahub.core.models import SchemaDiff
    from infrahub.log import InfrahubLogger
    from infrahub.profiles.replay import ProfileReplayRefresher
    from infrahub.services.adapters.event import InfrahubEventService
    from infrahub.services.adapters.workflow import InfrahubWorkflow
    from infrahub.workflows.models import WorkflowDefinition

    from .recompute_coalescing import PythonTargetResolver
    from .regeneration_barrier import RegenerationBarrier
    from .repository_merge_dispatcher import RepositoryMergeDispatcher


class PostMergeDispatcher:
    """Run the post-MERGED follow-ups and dispatch the merge events once a merge has committed.

    Follow-ups run after the merge is irreversibly committed, so a single failing submission must not
    abort the remaining ones or surface as a merge failure: each is logged and skipped on error.
    """

    def __init__(
        self,
        repository_merge_dispatcher: RepositoryMergeDispatcher,
        workflow: InfrahubWorkflow,
        event_service: InfrahubEventService,
        default_branch: Branch,
        python_resolver: PythonTargetResolver,
        barrier: RegenerationBarrier,
        profile_replay_refresher: ProfileReplayRefresher,
        logger: InfrahubLogger | None = None,
    ) -> None:
        self.repository_merge_dispatcher = repository_merge_dispatcher
        self.workflow = workflow
        self.event_service = event_service
        self.default_branch = default_branch
        self.python_resolver = python_resolver
        self.barrier = barrier
        self.profile_replay_refresher = profile_replay_refresher
        self.log = logger or get_logger()

    async def run_follow_ups(
        self,
        *,
        branch: Branch,
        context: InfrahubContext,
        proposed_change_id: str | None,
        ipam_node_details: list[IpamNodeDetails] | None,
        merge_diff_cache_key: str | None = None,
    ) -> None:
        # The user-visible merge is already done, so the follow-up trees must not inherit its
        # priority from the caller's context: each runs from a context stamped with its own lane,
        # which trickles down to all of its subtasks.
        medium_context = context.model_copy(update={"priority": WorkflowPriority.MEDIUM})
        low_context = context.model_copy(update={"priority": WorkflowPriority.LOW})

        # The repository merge issues a GraphQL write to the default branch, so it must run after the
        # write block is lifted; while protected it would be rejected as a write to the merging branch.
        with log_exception_guard(self.log, "Repository merge failed after branch merge committed"):
            await self.repository_merge_dispatcher.merge_repositories(context=medium_context)

        # Trigger the reconciliation of IPAM data now that the graph merge is complete.
        if ipam_node_details:
            await self._submit_workflow(
                context=medium_context,
                workflow_definition=IPAM_RECONCILIATION,
                parameters={"branch": self.default_branch.name, "ipam_node_details": ipam_node_details},
            )

        await self._submit_workflow(
            context=low_context,
            workflow_definition=BRANCH_CANCEL_PROPOSED_CHANGES,
            parameters={"branch_name": branch.name, "created_before": current_timestamp()},
            tags=[WorkflowTag.BRANCH.render(identifier=branch.name)],
        )

        if config.SETTINGS.main.delete_branch_after_merge and not branch.is_default:
            await self._submit_workflow(
                context=low_context,
                workflow_definition=BRANCH_DELETE,
                parameters={
                    "branch": branch.name,
                    "branch_id": str(branch.get_uuid()),
                    "proposed_change_id": proposed_change_id,
                },
            )

        await self._submit_workflow(
            context=low_context,
            workflow_definition=BRANCH_MERGE_POST_PROCESS,
            parameters={
                "source_branch": branch.name,
                "target_branch": self.default_branch.name,
                "merge_diff_cache_key": merge_diff_cache_key,
            },
        )

    async def dispatch_events(
        self,
        *,
        branch: Branch,
        proposed_change_id: str | None,
        node_events: Sequence[tuple[DiffAction, NodeChangelog]],
        context: InfrahubContext,
        schema_diff: SchemaDiff | None = None,
        schema_hash: str | None = None,
    ) -> None:
        event_context = context.to_event_context()
        merge_event = BranchMergedEvent(
            branch_name=branch.name,
            branch_id=str(branch.get_uuid()),
            proposed_change_id=proposed_change_id,
            meta=EventMeta.from_context(context=event_context, branch=self.default_branch),
        )

        events: list[InfrahubEvent] = [merge_event]
        if schema_diff is not None and schema_hash is not None:
            # Drive the display-label, HFID and computed-attribute backfills for destination-only nodes,
            # scoped to the elements the merge changed so the recompute stays narrow.
            events.append(
                SchemaUpdatedEvent(
                    branch_name=self.default_branch.name,
                    schema_hash=schema_hash,
                    changed_elements=build_changed_elements_payload(schema_diff),
                    meta=EventMeta.from_parent(parent=merge_event, branch=self.default_branch),
                )
            )
        changes: list[MergeChange] = []
        for action, node_changelog in node_events:
            mutation_action = MutationAction.from_diff_action(diff_action=action)
            meta = EventMeta.from_parent(parent=merge_event, branch=self.default_branch)
            meta.origin = NodeMutationOrigin.MERGE
            node_event_class = get_node_event(mutation_action)
            mutate_event = node_event_class(
                kind=node_changelog.node_kind,
                node_id=node_changelog.node_id,
                changelog=node_changelog,
                fields=node_changelog.updated_fields,
                meta=meta,
            )
            events.append(mutate_event)
            changes.append(
                MergeChange(
                    node_id=node_changelog.node_id,
                    kind=node_changelog.node_kind,
                    action=mutation_action.value,
                    changed_fields=frozenset(node_changelog.updated_fields),
                )
            )

        for event in events:
            with log_exception_guard(self.log, f"Failed to send post-merge event '{type(event).__name__}'"):
                await self.event_service.send(event=event)

        schema_branch = registry.schema.get_schema_branch(name=self.default_branch.name)
        with log_exception_guard(self.log, "Failed to submit the coalesced post-merge recompute"):
            coordinator = MergeRecomputeCoordinator(
                builder=CoalescedRecomputeBuilder(schema_branch=schema_branch),
                submitter=CoalescedRecomputeSubmitter(workflow=self.workflow),
                python_resolver=self.python_resolver,
                barrier=self.barrier,
            )
            await coordinator.run(changes=changes, branch=self.default_branch.name, context=event_context)

        with log_exception_guard(self.log, "Failed to submit the post-merge profile refresh"):
            await self.profile_replay_refresher.refresh(
                branch_name=self.default_branch.name,
                schema_branch=schema_branch,
                changelogs=node_events,
                # A follow-up of the merge, so it runs in its own lane like the rebase one.
                context=context.model_copy(update={"priority": WorkflowPriority.LOW}).to_event_context(),
            )

    async def _submit_workflow(
        self,
        *,
        context: InfrahubContext,
        workflow_definition: WorkflowDefinition,
        parameters: dict[str, Any],
        tags: list[str] | None = None,
    ) -> None:
        with log_exception_guard(self.log, f"Failed to enqueue post-merge workflow '{workflow_definition.name}'"):
            await self.workflow.submit_workflow(
                workflow=workflow_definition, context=context, parameters=parameters, tags=tags
            )

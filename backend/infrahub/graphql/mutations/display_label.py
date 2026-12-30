from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphene import Boolean, Field, InputObjectType, Mutation, String

from infrahub.core.account import ObjectPermission
from infrahub.core.changelog.builder import build_relationship_changelog_getter
from infrahub.core.constants import GlobalPermissions, PermissionAction, PermissionDecision
from infrahub.core.manager import NodeManager
from infrahub.core.registry import registry
from infrahub.database import retry_db_transaction
from infrahub.events import EventMeta
from infrahub.events.affected_nodes import AffectedNodesBuilder
from infrahub.events.constants import NodeMutationOrigin
from infrahub.events.node_action import NodeUpdatedEvent
from infrahub.exceptions import NodeNotFoundError, ValidationError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.mutations.report import MutationReporter, RequestedNodeOutcome, selected_report_fields
from infrahub.graphql.types.context import ContextInput
from infrahub.graphql.types.mutation_report import InfrahubNodeMutationAction, report_to_payload
from infrahub.log import get_log_data
from infrahub.permissions import define_global_permission_from_branch
from infrahub.worker import WORKER_IDENTITY

from .main import run_change_check

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.graphql.initialization import GraphqlContext


class InfrahubDisplayLabelUpdateInput(InputObjectType):
    id = String(required=True)
    kind = String(required=True)
    value = String(required=True)


class UpdateDisplayLabel(Mutation):
    class Arguments:
        data = InfrahubDisplayLabelUpdateInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()
    action = Field(InfrahubNodeMutationAction)

    @classmethod
    @retry_db_transaction(name="update_display_label")
    async def mutate(
        cls,
        _: dict,
        info: GraphQLResolveInfo,
        data: InfrahubDisplayLabelUpdateInput,
        context: ContextInput | None = None,
    ) -> UpdateDisplayLabel:
        graphql_context: GraphqlContext = info.context
        reporter = MutationReporter(affected_nodes_source=AffectedNodesBuilder())
        selected = selected_report_fields(fields=extract_graphql_fields(info=info))
        node_schema = registry.schema.get_node_schema(
            name=str(data.kind), branch=graphql_context.branch.name, duplicate=False
        )
        if not node_schema.display_label:
            raise ValidationError(input_value=f"{node_schema.kind}.display_label has not been defined for this kind.")

        graphql_context.active_permissions.raise_for_permissions(
            permissions=[
                define_global_permission_from_branch(
                    permission=GlobalPermissions.UPDATE_OBJECT_HFID_DISPLAY_LABEL,
                    branch_name=graphql_context.branch.name,
                ),
                ObjectPermission(
                    namespace=node_schema.namespace,
                    name=node_schema.name,
                    action=PermissionAction.UPDATE.value,
                    decision=PermissionDecision.ALLOW_DEFAULT.value
                    if graphql_context.branch.name == registry.default_branch
                    else PermissionDecision.ALLOW_OTHER.value,
                ),
            ],
            change_check_gets_every_write=True,
        )
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        if not (
            target_node := await NodeManager.get_one(
                db=graphql_context.db,
                kind=node_schema.kind,
                id=str(data.id),
                branch=graphql_context.branch,
                fields={"display_label": None},
            )
        ):
            raise NodeNotFoundError(
                node_type=node_schema.kind,
                identifier=str(data.id),
                message="The targeted node was not found in the database",
            )

        existing_label = (
            await target_node.get_display_label(db=graphql_context.db) if target_node.has_display_label() else None
        )
        outcome = RequestedNodeOutcome.UNCHANGED
        if str(data.value) != existing_label:
            outcome = RequestedNodeOutcome.UPDATED
            await target_node.set_display_label(value=str(data.value))

            async with graphql_context.db.start_transaction() as dbt:
                await target_node.save(db=dbt, fields=["display_label"], user_id=graphql_context.assigned_user_id)
                await run_change_check(
                    db=dbt,
                    branch=graphql_context.branch,
                    permissions=graphql_context.permissions,
                    collect=lambda collector: collector.node_change(
                        changelog=target_node.node_changelog,
                        fields={"display_label"},
                        action=PermissionAction.UPDATE,
                    ),
                )

            # The node is loaded without the fields its HFID reads, so the HFID is read from storage before the event is sent.
            await build_relationship_changelog_getter(db=graphql_context.db, branch=graphql_context.branch).enrich(
                primary_changelog=target_node.node_changelog
            )

            log_data = get_log_data()
            request_id = log_data.get("request_id", "")

            event = NodeUpdatedEvent(
                kind=node_schema.kind,
                node_id=target_node.get_id(),
                changelog=target_node.node_changelog,
                fields=["display_label"],
                meta=EventMeta(
                    context=graphql_context.to_event_context(),
                    initiator_id=WORKER_IDENTITY,
                    request_id=request_id,
                    account_id=graphql_context.active_account_session.account_id,
                    branch=graphql_context.branch,
                    origin=NodeMutationOrigin.LIVE,
                ),
            )
            await graphql_context.active_service.event.send(event=event)

        report = reporter.report(selected=selected, outcome=outcome, events=None, known_changelogs=[])
        result: dict[str, Any] = {"ok": True, "action": report_to_payload(report=report)["action"]}

        return cls(**result)

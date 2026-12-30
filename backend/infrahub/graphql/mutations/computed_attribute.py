from __future__ import annotations

from typing import TYPE_CHECKING, Any

from graphene import Boolean, Field, InputObjectType, List, Mutation, NonNull, String

from infrahub.core.account import ObjectPermission
from infrahub.core.changelog.builder import build_relationship_changelog_getter
from infrahub.core.constants import ComputedAttributeKind, PermissionAction, PermissionDecision
from infrahub.core.manager import NodeManager
from infrahub.core.protocols import CoreTransformPython
from infrahub.core.registry import registry
from infrahub.database import retry_db_transaction
from infrahub.events import EventMeta
from infrahub.events.affected_nodes import AffectedNodesBuilder
from infrahub.events.constants import NodeMutationOrigin
from infrahub.events.node_action import NodeUpdatedEvent
from infrahub.exceptions import NodeNotFoundError, ProcessingError, ValidationError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.mutations.report import MutationReporter, RequestedNodeOutcome, selected_report_fields
from infrahub.graphql.types.context import ContextInput
from infrahub.graphql.types.mutation_report import InfrahubNodeMutationAction, report_to_payload
from infrahub.log import get_log_data
from infrahub.worker import WORKER_IDENTITY
from infrahub.workers.dependencies import get_workflow
from infrahub.workflows.catalogue import (
    COMPUTED_ATTRIBUTE_PROCESS_JINJA2,
    COMPUTED_ATTRIBUTE_PROCESS_TRANSFORM,
    TRIGGER_UPDATE_JINJA_COMPUTED_ATTRIBUTES,
    TRIGGER_UPDATE_PYTHON_COMPUTED_ATTRIBUTES,
)

from .main import run_change_check

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.graphql.initialization import GraphqlContext


class InfrahubComputedAttributeUpdateInput(InputObjectType):
    id = String(required=True)
    kind = String(required=True)
    attribute = String(required=True)
    value = String(required=True)


class UpdateComputedAttribute(Mutation):
    class Arguments:
        data = InfrahubComputedAttributeUpdateInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()
    action = Field(InfrahubNodeMutationAction)

    @classmethod
    @retry_db_transaction(name="update_computed_attribute")
    async def mutate(
        cls,
        _: dict,
        info: GraphQLResolveInfo,
        data: InfrahubComputedAttributeUpdateInput,
        context: ContextInput | None = None,
    ) -> UpdateComputedAttribute:
        graphql_context: GraphqlContext = info.context
        reporter = MutationReporter(affected_nodes_source=AffectedNodesBuilder())
        selected = selected_report_fields(fields=extract_graphql_fields(info=info))
        node_schema = registry.schema.get_node_schema(
            name=str(data.kind), branch=graphql_context.branch.name, duplicate=False
        )
        target_attribute = node_schema.get_attribute(name=str(data.attribute))
        if (
            not target_attribute.computed_attribute
            or target_attribute.computed_attribute.kind == ComputedAttributeKind.USER
        ):
            raise ValidationError(input_value=f"{node_schema.kind}.{target_attribute.name} is not a computed attribute")

        # The mutation runs the change check on the attribute that it writes.
        graphql_context.active_permissions.raise_for_permission(
            permission=ObjectPermission(
                namespace=node_schema.namespace,
                name=node_schema.name,
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.ALLOW_DEFAULT.value
                if graphql_context.branch.name == registry.default_branch
                else PermissionDecision.ALLOW_OTHER.value,
            ),
            change_check_gets_every_write=True,
        )
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        if not (
            target_node := await NodeManager.get_one(
                db=graphql_context.db,
                kind=node_schema.kind,
                id=str(data.id),
                branch=graphql_context.branch,
                fields={target_attribute.name: None, "display_label": None},
            )
        ):
            raise NodeNotFoundError(
                node_type="target_node",
                identifier=str(data.id),
                message="The indicated node was not found in the database",
            )

        attribute_field = getattr(target_node, str(data.attribute), None)
        if not attribute_field:
            raise NodeNotFoundError(
                node_type="target_node",
                identifier=str(data.id),
                message="The indicated node does not have the specified attribute_name",
            )
        outcome = RequestedNodeOutcome.UNCHANGED
        if attribute_field.value != str(data.value):
            outcome = RequestedNodeOutcome.UPDATED
            attribute_field.value = str(data.value)
            async with graphql_context.db.start_transaction() as dbt:
                await target_node.save(db=dbt, fields=[str(data.attribute)], user_id=graphql_context.assigned_user_id)
                await run_change_check(
                    db=dbt,
                    branch=graphql_context.branch,
                    permissions=graphql_context.permissions,
                    collect=lambda collector: collector.node_change(
                        changelog=target_node.node_changelog,
                        fields={target_attribute.name},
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
                fields=[str(data.attribute)],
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


class InfrahubComputedAttributeRecomputeInput(InputObjectType):
    kind = String(required=True, description="Kind of the node to update")
    attribute = String(required=True, description="Name of the computed attribute that must be recomputed")
    node_ids = List(NonNull(String), description="ID of the nodes for which the attribute must be recomputed")


class RecomputeComputedAttribute(Mutation):
    class Arguments:
        data = InfrahubComputedAttributeRecomputeInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()

    @classmethod
    @retry_db_transaction(name="update_computed_attribute")
    async def mutate(
        cls,
        _: dict,
        info: GraphQLResolveInfo,
        data: InfrahubComputedAttributeRecomputeInput,
        context: ContextInput | None = None,
    ) -> RecomputeComputedAttribute:
        graphql_context: GraphqlContext = info.context
        node_schema = registry.schema.get_node_schema(
            name=str(data.kind), branch=graphql_context.branch.name, duplicate=False
        )

        graphql_context.active_permissions.raise_for_permission(
            permission=ObjectPermission(
                namespace=node_schema.namespace,
                name=node_schema.name,
                action=PermissionAction.UPDATE.value,
                decision=PermissionDecision.ALLOW_DEFAULT.value
                if graphql_context.branch.name == registry.default_branch
                else PermissionDecision.ALLOW_OTHER.value,
            )
        )
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        attribute = node_schema.get_attribute(name=str(data.attribute))

        if not attribute:
            raise ProcessingError(
                message=f"The indicated node does not have the specified attribute '{data.attribute}'"
            )
        if not attribute.computed_attribute:
            raise ProcessingError(
                message=f"The indicated node does not use a computed attribute for the specified attribute '{data.attribute}'"
            )

        recalculate_single_workflow = COMPUTED_ATTRIBUTE_PROCESS_JINJA2
        recalculate_all_workflow = TRIGGER_UPDATE_JINJA_COMPUTED_ATTRIBUTES
        if attribute.computed_attribute.kind == ComputedAttributeKind.TRANSFORM_PYTHON:
            if not await NodeManager.query(
                db=graphql_context.db,
                branch=graphql_context.branch,
                schema=CoreTransformPython,
                filters={"name__value": attribute.computed_attribute.transform},
            ):
                raise ProcessingError(
                    message=f"The transform for the indicated node computed attribute for the specified attribute '{data.attribute}' does not exist"
                )

            recalculate_single_workflow = COMPUTED_ATTRIBUTE_PROCESS_TRANSFORM
            recalculate_all_workflow = TRIGGER_UPDATE_PYTHON_COMPUTED_ATTRIBUTES

        if data.node_ids:
            nodes = await NodeManager.get_many(
                db=graphql_context.db, branch=graphql_context.branch, ids=list(data.node_ids)
            )
            for node in nodes.values():
                await get_workflow().submit_workflow(
                    workflow=recalculate_single_workflow,
                    context=graphql_context.get_context(),
                    parameters={
                        "branch_name": graphql_context.branch.name,
                        "computed_attribute_name": str(data.attribute),
                        "computed_attribute_kind": node_schema.kind,
                        "node_kind": node_schema.kind,
                        "object_id": node.id,
                        "context": context,
                    },
                )
        else:
            await get_workflow().submit_workflow(
                workflow=recalculate_all_workflow,
                context=graphql_context.get_context(),
                parameters={
                    "branch_name": graphql_context.branch.name,
                    "computed_attribute_name": str(data.attribute),
                    "computed_attribute_kind": node_schema.kind,
                    "context": context,
                },
            )

        result: dict[str, Any] = {"ok": True}
        return cls(**result)

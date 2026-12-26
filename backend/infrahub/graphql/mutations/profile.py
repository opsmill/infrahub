from __future__ import annotations

from typing import TYPE_CHECKING, Any, Self

from graphene import Boolean, InputObjectType, Mutation, String
from graphql import GraphQLResolveInfo
from opentelemetry import trace

from infrahub.core.constants import MetadataOptions
from infrahub.core.manager import NodeManager
from infrahub.core.relationship.constraints.profiles_removal import RelationshipProfileRemovalConstraint
from infrahub.core.schema import ProfileSchema
from infrahub.core.timestamp import Timestamp
from infrahub.dependencies.registry import get_component_registry
from infrahub.exceptions import ValidationError
from infrahub.graphql.types.context import ContextInput
from infrahub.log import get_logger
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.node_applier import NodeProfilesApplier
from infrahub.profiles.submission import submit_profile_refresh
from infrahub.utils import log_exception_guard

from .main import InfrahubMutationMixin, InfrahubMutationOptions

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence

    from graphql import GraphQLResolveInfo

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.database import InfrahubDatabase
    from infrahub.events.models import EventContext
    from infrahub.graphql.initialization import GraphqlContext
    from infrahub.services.adapters.workflow import InfrahubWorkflow

log = get_logger()

PROFILE_PEER_RELATIONSHIP_NAMES = ("related_nodes", "related_templates")


class InfrahubProfileMutation(InfrahubMutationMixin, Mutation):
    @classmethod
    def change_check_gets_every_write(cls) -> bool:
        return False

    @classmethod
    def __init_subclass_with_meta__(
        cls,
        schema: ProfileSchema,
        _meta: InfrahubMutationOptions | None = None,
        **options: dict[str, Any],
    ) -> None:
        # Make sure schema is a valid NodeSchema Node Class
        if not isinstance(schema, ProfileSchema):
            raise ValueError(f"You need to pass a valid ProfileSchema in '{cls.__name__}.Meta', received '{schema}'")

        if not _meta:
            _meta = InfrahubMutationOptions(cls)
        _meta.schema = schema

        super().__init_subclass_with_meta__(_meta=_meta, **options)

    @classmethod
    def _validate_no_resource_pools_in_data(cls, data: InputObjectType) -> None:
        """Validate that no relationships in the data use from_pool.

        Profiles cannot use resource pools as the source for relationship values.

        Raises:
            ValidationError: If any relationship data contains from_pool.

        """
        schema: ProfileSchema = cls._meta.active_schema
        for rel_schema in schema.relationships:
            rel_name = rel_schema.name
            if rel_name not in data:
                continue

            rel_data = data[rel_name]
            if rel_data is None:
                continue

            # Handle both single relationships and lists
            items = [rel_data] if not isinstance(rel_data, list) else rel_data
            for item in items:
                # An unset field is absent from the input rather than present as a None value, and
                # an explicit null names no pool either, so only a `from_pool` carrying an actual
                # pool reference reaches the raise.
                if isinstance(item, dict) and item.get("from_pool") is not None:
                    raise ValidationError(
                        {rel_name: "Resource pools cannot be used as the source for relationship values in Profiles"}
                    )

    @classmethod
    async def _send_profile_refresh_workflows(
        cls,
        db: InfrahubDatabase,
        workflow_service: InfrahubWorkflow,
        branch_name: str,
        obj: Node,
        context: EventContext,
        node_ids: list[str] | None = None,
    ) -> None:
        if not node_ids:
            # A copy, so that the templates do not join the peers held by the manager.
            related_nodes = list(await obj.related_nodes.get_relationships(db=db))
            if hasattr(obj, "related_templates"):
                related_nodes.extend(await obj.related_templates.get_relationships(db=db))
            node_ids = [rel.peer_id for rel in related_nodes]
        if node_ids:
            await submit_profile_refresh(
                workflow=workflow_service,
                branch_name=branch_name,
                node_ids=node_ids,
                context=context,
                profile_id=obj.id,
            )

    @classmethod
    async def _get_profile_related_node_ids(
        cls, db: InfrahubDatabase, obj: Node, rel_names: Sequence[str] = PROFILE_PEER_RELATIONSHIP_NAMES
    ) -> set[str]:
        related_node_ids: set[str] = set()
        for rel_name in rel_names:
            if rel_name not in obj.get_schema().relationship_names:
                continue
            for rel in await obj.get_relationship(name=rel_name).get_relationships(db=db):
                if rel.peer_id:
                    related_node_ids.add(rel.peer_id)
        return related_node_ids

    @classmethod
    async def mutate_create(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        database: InfrahubDatabase | None = None,
        override_data: dict[str, Any] | None = None,
    ) -> tuple[Node, Self]:
        cls._validate_no_resource_pools_in_data(data)

        graphql_context: GraphqlContext = info.context
        db = database or graphql_context.db
        workflow_service = graphql_context.active_service.workflow

        obj, mutation = await super().mutate_create(
            info=info, data=data, branch=branch, database=database, override_data=override_data
        )
        await cls._send_profile_refresh_workflows(
            db=db,
            workflow_service=workflow_service,
            branch_name=branch.name,
            obj=obj,
            context=graphql_context.to_event_context(),
        )

        return obj, mutation

    @classmethod
    async def _call_mutate_update(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        db: InfrahubDatabase,
        obj: Node,
        skip_uniqueness_check: bool = False,
        sent_fields: Collection[str] | None = None,
    ) -> tuple[Node, Self]:
        cls._validate_no_resource_pools_in_data(data)

        workflow_service = info.context.active_service.workflow
        # Only these payload fields can change the peers, and a read of all peers is slow on a large profile.
        rel_names = [rel_name for rel_name in PROFILE_PEER_RELATIONSHIP_NAMES if rel_name in data]
        original_related_node_ids = await cls._get_profile_related_node_ids(db=db, obj=obj, rel_names=rel_names)

        obj, mutation = await super()._call_mutate_update(
            info=info,
            data=data,
            branch=branch,
            db=db,
            obj=obj,
            skip_uniqueness_check=skip_uniqueness_check,
            sent_fields=sent_fields,
        )

        updated_related_node_ids = await cls._get_profile_related_node_ids(db=db, obj=obj, rel_names=rel_names)

        # The automation of the profile does not trigger on these relationships, so the added and removed peers
        # are refreshed here.
        if changed_node_ids := original_related_node_ids ^ updated_related_node_ids:
            # The change is committed, so a client error would invite a retry that adds or removes no peer.
            with log_exception_guard(log, f"Failed to submit the profile refresh of the peers of {obj.get_id()}"):
                await cls._send_profile_refresh_workflows(
                    db=db,
                    workflow_service=workflow_service,
                    branch_name=branch.name,
                    obj=obj,
                    context=info.context.to_event_context(),
                    node_ids=sorted(changed_node_ids),
                )

        return obj, mutation

    @classmethod
    async def _delete_obj(cls, graphql_context: GraphqlContext, branch: Branch, obj: Node) -> list[Node]:
        db = graphql_context.db
        workflow_service = graphql_context.active_service.workflow
        related_node_ids = await cls._get_profile_related_node_ids(db=db, obj=obj)

        profile_schema: ProfileSchema = obj.get_schema()
        component_registry = get_component_registry()
        constraint = await component_registry.get_component(RelationshipProfileRemovalConstraint, db=db, branch=branch)
        await constraint.validate_profile_deletion(profile=obj, profile_schema=profile_schema)

        deleted = await super()._delete_obj(graphql_context=graphql_context, branch=branch, obj=obj)
        await cls._send_profile_refresh_workflows(
            db=db,
            workflow_service=workflow_service,
            branch_name=branch.name,
            obj=obj,
            context=graphql_context.to_event_context(),
            node_ids=list(related_node_ids),
        )
        return deleted


class ProfilesRefreshInput(InputObjectType):
    id = String(required=False)


class InfrahubProfilesRefresh(Mutation):
    class Arguments:
        data = ProfilesRefreshInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()

    @classmethod
    @trace.get_tracer(__name__).start_as_current_span("profiles_refresh")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: ProfilesRefreshInput,
        context: ContextInput | None = None,  # noqa: ARG003
    ) -> Self:
        graphql_context: GraphqlContext = info.context
        db = graphql_context.db
        branch = graphql_context.branch
        obj = await NodeManager.get_one(
            db=db,
            branch=branch,
            id=str(data.id),
            include_metadata=MetadataOptions.SOURCE,
            raise_on_error=True,
        )
        node_profiles_applier = NodeProfilesApplier(
            db=db, branch=branch, profile_data_reader=ProfileDataReader(db=db, branch=branch)
        )
        updated_fields = await node_profiles_applier.apply_profiles(node=obj, profiles_changed=True)
        if updated_fields:
            at = Timestamp()
            await obj.save(db=db, fields=updated_fields, user_id=graphql_context.assigned_user_id, at=at)
            await node_profiles_applier.store_sources(node=obj, user_id=graphql_context.assigned_user_id, at=at)

        return cls(ok=True)

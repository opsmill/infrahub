from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Self

from graphene import InputObjectType, Mutation
from graphene.types.mutation import MutationOptions
from infrahub_sdk.utils import extract_fields_first_node
from opentelemetry import trace

from infrahub import lock
from infrahub.core import registry
from infrahub.core.constants import (
    NODE_METADATA_PREFIX,
    PROFILE_NODE_RELATIONSHIP_IDENTIFIER,
    PROFILES_RELATIONSHIP_NAME,
    SYSTEM_USER_ID,
    InfrahubKind,
    MetadataOptions,
    MutationAction,
    PermissionAction,
)
from infrahub.core.constraint.node.runner import NodeConstraintRunner
from infrahub.core.file_processor import FileUploadProcessor
from infrahub.core.manager import NodeManager
from infrahub.core.node.create import create_node, get_profile_ids
from infrahub.core.ownership.input import OwnerInputParser
from infrahub.core.ownership.models import HolderList
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.resolver import OwnershipResolver
from infrahub.core.ownership.writer import OwnerStatesWrite, store_owner_states
from infrahub.core.query.relationship import RelationshipGetByIdentifierQuery
from infrahub.core.schema import MainSchemaTypes, NodeSchema
from infrahub.core.schema.generic_schema import GenericSchema
from infrahub.core.schema.profile_schema import ProfileSchema
from infrahub.core.schema.template_schema import TemplateSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import retry_db_transaction
from infrahub.dependencies.registry import get_component_registry
from infrahub.errors.validation import raise_classified_from_validation_error
from infrahub.events.affected_nodes import AffectedNodesBuilder
from infrahub.events.generator import generate_node_mutation_events
from infrahub.exceptions import HFIDViolatedError, InitializationError, NodeNotFoundError, ValidationError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.mutations.report import MutationReporter, RequestedNodeOutcome, selected_report_fields
from infrahub.graphql.types.mutation_report import NodeMutationActionValue, report_to_payload
from infrahub.lock import InfrahubMultiLock
from infrahub.log import get_log_data, get_logger
from infrahub.permissions.change_check.collector import ChangeSetCollector, sent_owner_holders
from infrahub.permissions.change_check.exceptions import ChangeRefusedError
from infrahub.pools.attribute_pool_applier_factory import build_attribute_pool_applier
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.node_applier import NodeProfilesApplier
from infrahub.workers.dependencies import get_change_check

from ...core.node.lock_utils import apply_payload_for_lock_names, get_lock_names_on_object_mutation
from .node_getter.by_default_filter import MutationNodeGetterByDefaultFilter
from .relationship_input import read_relationship_inputs

if TYPE_CHECKING:
    from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

    from graphql import GraphQLResolveInfo
    from starlette.datastructures import UploadFile

    from infrahub.core.branch import Branch
    from infrahub.core.manager import BeforeDelete
    from infrahub.core.mutation_context import RecordedNode
    from infrahub.core.node import Node
    from infrahub.core.node.create import AfterSave
    from infrahub.core.ownership.models import HolderKey, ResolvedOwnership, StoredOwnerState
    from infrahub.core.query.relationship import RelationshipPeersData
    from infrahub.database import InfrahubDatabase
    from infrahub.events import InfrahubEvent
    from infrahub.graphql.types.context import ContextInput
    from infrahub.permissions.change_check.models import ChangeSet
    from infrahub.permissions.manager import PermissionManager

    from ..initialization import GraphqlContext


log = get_logger()


async def build_node_mutation_events(
    node: Node,
    graphql_context: GraphqlContext,
    action: MutationAction,
    deleted_nodes: list[Node] | None = None,
    recorded_nodes: list[RecordedNode] | None = None,
) -> list[InfrahubEvent] | None:
    """Build the events of a node mutation.

    Returns None when the request cannot send events, so it builds none, and an empty list when neither the node
    nor a node recorded on its mutation context has changes.
    """
    if not graphql_context.background or not graphql_context.account_session or not graphql_context.service:
        return None
    if not (node.has_changelog and node.node_changelog.has_changes) and not any(
        recorded.node.has_changelog and recorded.node.node_changelog.has_changes for recorded in recorded_nodes or []
    ):
        return []

    log_data = get_log_data()
    request_id = log_data.get("request_id", "")
    with trace.get_tracer(__name__).start_as_current_span("changelog.emit_node_mutation_events") as span:
        span.set_attribute("changelog.action", action.value)
        span.set_attribute("changelog.node_kind", node.get_kind())
        span.set_attribute("changelog.deleted_node_count", len(deleted_nodes or []))
        events = await generate_node_mutation_events(
            node=node,
            deleted_nodes=deleted_nodes or [],
            db=graphql_context.db,
            branch=graphql_context.branch,
            context=graphql_context.to_event_context(),
            request_id=request_id,
            action=action,
            recorded_nodes=recorded_nodes or [],
        )
        span.set_attribute("changelog.event_count", len(events))
    return events


def send_mutation_events(graphql_context: GraphqlContext, events: Sequence[InfrahubEvent] | None) -> None:
    """Send each event in a background task of the request."""
    if not events or not graphql_context.background:
        return
    for event in events:
        graphql_context.background.add_task(graphql_context.active_service.event.send, event)


async def parse_owner_input(
    db: InfrahubDatabase, branch: Branch, data: Mapping[str, Any], schema: MainSchemaTypes, node_id: str | None = None
) -> dict[HolderKey, StoredOwnerState]:
    """Return the owner states that the input of a mutation gives to a node of the schema.

    The input gives owners in `node_metadata` and next to the value of an attribute.

    Raises:
        ValidationError: When an owner of the input is not valid.

    """
    lookup = OwnershipRepository(db=db, branch=branch, at=None)
    parser = OwnerInputParser(
        schema_branch=db.schema.get_schema_branch(name=branch.name),
        lookup=lookup,
        default_branch_lookup=lookup
        if branch.is_default
        else OwnershipRepository(db=db, branch=registry.get_branch_from_registry(), at=None),
    )
    return await parser.parse(
        node_metadata=data.get(NODE_METADATA_PREFIX) or {}, schema=schema, data=data, node_id=node_id
    )


async def run_change_check(
    db: InfrahubDatabase,
    branch: Branch,
    permissions: PermissionManager | None,
    collect: Callable[[ChangeSetCollector], ChangeSet],
) -> None:
    """Refuse the change of a mutation when the change check refuses one of its items.

    A request without permissions has no account session, so its change set is not built and nothing is checked.

    Args:
        db: The transaction of the mutation.
        branch: The branch of the mutation.
        permissions: The permissions of the request.
        collect: Builds the change set of the mutation.

    Raises:
        ChangeRefusedError: When the change check refuses one item or more.

    """
    if permissions is None:
        return
    change_set = collect(ChangeSetCollector(schema_branch=db.schema.get_schema_branch(name=branch.name)))
    if change_set.is_empty:
        return
    refusals = await get_change_check().check(db=db, branch=branch, permissions=permissions, change_set=change_set)
    if refusals:
        raise ChangeRefusedError(refusals=refusals)


async def resolve_sent_owners(
    db: InfrahubDatabase,
    branch: Branch,
    permissions: PermissionManager | None,
    node_id: str,
    owner_holders: Iterable[HolderKey],
) -> dict[HolderKey, ResolvedOwnership]:
    """Return the owners that apply to each holder of the node that the user sends owners for, before the write.

    A request without permissions gets no change check, and a change check that does not read the previous owners
    gets none, so nothing is read for them.
    """
    holders = [holder for holder in owner_holders if holder.holds == HolderList.OWNERS]
    if permissions is None or not holders or not get_change_check().needs_previous_ownership:
        return {}
    resolver = OwnershipResolver(repository=OwnershipRepository(db=db, branch=branch, at=None), liveness=True)
    resolved = await resolver.resolve_holders(holders=[(node_id, holder) for holder in holders])
    return {holder: ownership for (_, holder), ownership in resolved.items()}


def check_create(
    branch: Branch,
    permissions: PermissionManager | None,
    fields: Collection[str],
    owner_holders: Iterable[HolderKey] = (),
) -> AfterSave:
    """Return the change check of a create, which runs in the transaction of the create with the saved node.

    Args:
        branch: The branch of the mutation.
        permissions: The permissions of the request.
        fields: The names of the input of the node that the user sent.
        owner_holders: The holders that the user sent owners or sources for.

    """
    holders = list(owner_holders)

    async def check(db: InfrahubDatabase, node: Node) -> None:
        await run_change_check(
            db=db,
            branch=branch,
            permissions=permissions,
            collect=lambda collector: collector.node_change(
                changelog=node.node_changelog, fields=fields, action=PermissionAction.CREATE, owner_holders=holders
            ),
        )

    return check


async def read_deleted_profile_relationships(
    db: InfrahubDatabase, branch: Branch, permissions: PermissionManager | None, nodes: Iterable[Node]
) -> list[RelationshipPeersData]:
    """Return the relationships between the profiles among the nodes of a delete and the nodes that use these profiles.

    One query reads them for all the profiles, and it must run before the delete is written. A request without
    permissions gets no change check, and a change check that does not read the nodes of a deleted profile gets
    none, so nothing is read for them. A delete without a profile reads nothing either.
    """
    profile_ids = sorted(node.get_id() for node in nodes if node.get_schema().is_profile_schema)
    if permissions is None or not profile_ids or not get_change_check().needs_nodes_of_deleted_profiles:
        return []
    query = await RelationshipGetByIdentifierQuery.init(
        db=db, branch=branch, identifiers=[PROFILE_NODE_RELATIONSHIP_IDENTIFIER], node_ids=profile_ids
    )
    await query.execute(db=db)
    return list(query.get_peers())


def check_delete(branch: Branch, permissions: PermissionManager | None, requested: Node) -> BeforeDelete:
    """Return the change check of the delete of `requested`, which runs with every node that the delete removes."""

    async def check(db: InfrahubDatabase, nodes: list[Node]) -> None:
        profile_relationships = await read_deleted_profile_relationships(
            db=db, branch=branch, permissions=permissions, nodes=nodes
        )
        await run_change_check(
            db=db,
            branch=branch,
            permissions=permissions,
            collect=lambda collector: collector.delete(
                kinds_by_id={node.get_id(): node.get_kind() for node in nodes},
                requested_ids={requested.get_id()},
                profile_relationships=profile_relationships,
            ),
        )

    return check


async def create_node_with_owners(
    data: Mapping[str, Any],
    db: InfrahubDatabase,
    branch: Branch,
    schema: MainSchemaTypes,
    user_id: str = SYSTEM_USER_ID,
    owners_user_id: str | None = None,
    permissions: PermissionManager | None = None,
    sent_fields: Collection[str] | None = None,
) -> Node:
    """Create a node, and store the owners that its `node_metadata` input gives in the transaction of the create.

    The change check runs last in that transaction.

    Args:
        owners_user_id: The account that writes the owners and the sources. Defaults to `user_id`.
        permissions: The permissions of the request. Without them, no change check runs.
        sent_fields: The names of the input that the user sent, when `data` also holds values that the mutation
            added. Defaults to the keys of `data`.

    Raises:
        ValidationError: When an owner of the input is not valid. Nothing is created then.
        ChangeRefusedError: When the change check refuses the create. Nothing is created then.

    """
    owner_states = await parse_owner_input(db=db, branch=branch, data=data, schema=schema)

    return await create_node(
        data={key: value for key, value in data.items() if key != NODE_METADATA_PREFIX},
        db=db,
        branch=branch,
        schema=schema,
        user_id=user_id,
        owner_write=OwnerStatesWrite(owner_states=owner_states, user_id=owners_user_id or user_id)
        if owner_states
        else None,
        change_check=check_create(
            branch=branch,
            permissions=permissions,
            fields=set(data) if sent_fields is None else sent_fields,
            owner_holders=sent_owner_holders(data=data, owner_holders=owner_states),
        ),
    )


async def emit_node_mutation_events(
    node: Node,
    graphql_context: GraphqlContext,
    action: MutationAction,
    deleted_nodes: list[Node] | None = None,
    recorded_nodes: list[RecordedNode] | None = None,
) -> None:
    events = await build_node_mutation_events(
        node=node,
        graphql_context=graphql_context,
        action=action,
        deleted_nodes=deleted_nodes,
        recorded_nodes=recorded_nodes,
    )
    send_mutation_events(graphql_context=graphql_context, events=events)


def _requested_node_outcome(node: Node, action: MutationAction) -> RequestedNodeOutcome | None:
    if action == MutationAction.DELETED:
        return None
    if action == MutationAction.CREATED:
        return RequestedNodeOutcome.CREATED
    if node.has_changelog and node.node_changelog.has_changes:
        return RequestedNodeOutcome.UPDATED
    return RequestedNodeOutcome.UNCHANGED


@dataclass
class UpsertResult:
    node: Node
    mutation: InfrahubMutationMixin
    created: bool
    file_stored: bool = False


@dataclass
class DeleteResult:
    node: Node
    mutation: InfrahubMutationMixin
    deleted_nodes: list[Node] = field(default_factory=list)


# ------------------------------------------
# Infrahub GraphQLType
# ------------------------------------------
class InfrahubMutationOptions(MutationOptions):
    schema: MainSchemaTypes | None = None

    @property
    def active_schema(self) -> MainSchemaTypes:
        if self.schema:
            return self.schema
        raise InitializationError("This class is not initialized with a schema")


class InfrahubMutationMixin:
    _meta: InfrahubMutationOptions
    action: NodeMutationActionValue | None
    affected_nodes: list[dict[str, Any]] | None

    @classmethod
    async def _process_file(
        cls,
        file_processor: FileUploadProcessor | None,
        data: InputObjectType,
        node: Node | None = None,
    ) -> bool:
        """Process file upload and update mutation data with file attributes.

        For idempotent operations (upsert), pass the existing node to compare checksums.
        If checksums match, storage is skipped and data is not updated.

        Args:
            file_processor: The file processor to use, or None if no file was uploaded.
            data: The mutation data to update with file attributes.
            node: Optional existing node for checksum comparison.

        Returns:
            `True` if a file was stored, `False` otherwise.

        """
        if not file_processor:
            return False

        result = await file_processor.process(node=node)
        if not result:
            return False

        data.update(
            {
                "file_name": {"value": result.metadata.file_name},
                "checksum": {"value": result.metadata.checksum},
                "file_size": {"value": result.metadata.file_size},
                "file_type": {"value": result.metadata.file_type},
                "storage_id": {"value": result.storage_id},
            }
        )
        return True

    @classmethod
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: InputObjectType,
        context: ContextInput | None = None,
        **kwargs: Any,
    ) -> Self:
        graphql_context: GraphqlContext = info.context
        reporter = MutationReporter(affected_nodes_source=AffectedNodesBuilder())
        selected = selected_report_fields(fields=extract_graphql_fields(info=info))
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        file: UploadFile | None = kwargs.pop("file", None)
        file_processor = FileUploadProcessor(file=file) if file else None
        file_stored = False

        obj = None
        mutation = None
        action = MutationAction.UNDEFINED
        deleted_nodes: list[Node] = []
        mutation_succeeded = False
        try:
            data = read_relationship_inputs(data=data, schema=cls._meta.active_schema)
            if "Create" in cls.__name__:
                file_stored = await cls._process_file(file_processor=file_processor, data=data)
                obj, mutation = await cls.mutate_create(info=info, branch=graphql_context.branch, data=data)
                action = MutationAction.CREATED
            elif "Update" in cls.__name__:
                file_stored = await cls._process_file(file_processor=file_processor, data=data)
                obj, mutation = await cls.mutate_update(info=info, branch=graphql_context.branch, data=data, **kwargs)
                action = MutationAction.UPDATED
            elif "Upsert" in cls.__name__:
                node_manager = NodeManager()
                node_getter_default_filter = MutationNodeGetterByDefaultFilter(
                    db=graphql_context.db, node_manager=node_manager
                )
                upsert_result = await cls.mutate_upsert(
                    info=info,
                    branch=graphql_context.branch,
                    data=data,
                    node_getter_default_filter=node_getter_default_filter,
                    file_processor=file_processor,
                    **kwargs,
                )
                obj = upsert_result.node
                mutation = upsert_result.mutation
                file_stored = upsert_result.file_stored
                if upsert_result.created:
                    action = MutationAction.CREATED
                else:
                    action = MutationAction.UPDATED
            elif "Delete" in cls.__name__:
                delete_result = await cls.mutate_delete(info=info, branch=graphql_context.branch, data=data, **kwargs)
                obj = delete_result.node
                mutation = delete_result.mutation
                deleted_nodes = delete_result.deleted_nodes

                action = MutationAction.DELETED
            else:
                raise ValueError(
                    f"Unexpected class Name: {cls.__name__}, should end with Create, Update, Upsert, or Delete"
                )
            mutation_succeeded = True
        except ValidationError as exc:
            # The new catalogued subclasses (AttributeRequiredError, AttributeInvalidTypeError,
            # AttributeConstraintViolationError) are already classified — let them propagate
            # unchanged so the formatter can read their typed attributes directly.
            # The reason we need to have this here is to enrich the ValidationError exceptions,
            # this is to avoid having to refactor all the places where those errors are raised.
            # Once that job is completed we'll be able to remove this again.
            if exc.__class__ is ValidationError:
                info_path = list(info.path.as_list()) if info.path is not None else []
                raise_classified_from_validation_error(
                    exc, node_kind=cls._meta.active_schema.kind, path=[*info_path, "data"]
                )
            raise
        finally:
            if file_processor and file_stored and not mutation_succeeded:
                file_processor.delete_file()

        # Reset the time of the query to guarantee that all resolvers executed after this point will account for the changes
        graphql_context.at = Timestamp()

        mutation_context = obj._mutation_context if obj else None
        recorded_nodes = mutation_context.recorded_nodes if mutation_context else None

        events = await build_node_mutation_events(
            node=obj,
            graphql_context=graphql_context,
            action=action,
            deleted_nodes=deleted_nodes,
            recorded_nodes=recorded_nodes,
        )
        send_mutation_events(graphql_context=graphql_context, events=events)

        report = reporter.report(
            selected=selected,
            outcome=_requested_node_outcome(node=obj, action=action),
            events=events,
            known_changelogs=[],
        )
        if mutation is not None:
            payload = report_to_payload(report=report)
            mutation.action = payload["action"]
            mutation.affected_nodes = payload["affected_nodes"]

        return mutation

    @classmethod
    async def mutate_create(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        database: InfrahubDatabase | None = None,
        override_data: dict[str, Any] | None = None,
    ) -> tuple[Node, Self]:
        graphql_context: GraphqlContext = info.context
        db = database or graphql_context.db
        schema = cls._meta.active_schema

        create_data = dict(data)
        create_data.update(override_data or {})

        obj = await create_node_with_owners(
            data=create_data,
            db=db,
            branch=branch,
            schema=schema,
            user_id=graphql_context.assigned_user_id,
            permissions=graphql_context.permissions,
            sent_fields=set(data),
        )

        graphql_response = await build_graphql_response(info=info, db=db, obj=obj)
        return obj, cls(**graphql_response)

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
        """Wrapper around mutate_update to potentially activate locking and call it within a database transaction."""
        # Prepare a clone to compute locks without triggering pool allocations
        preview_obj = await NodeManager.get_one_by_id_or_default_filter(
            db=db,
            kind=obj.get_kind(),
            id=obj.get_id(),
            branch=branch,
        )
        await apply_payload_for_lock_names(db=db, node=preview_obj, data=data)

        schema_branch = db.schema.get_schema_branch(name=branch.name)
        lock_names = get_lock_names_on_object_mutation(node=preview_obj, schema_branch=schema_branch)

        # FIXME: do not lock when data does not contain uniqueness constraint fields or resource pool allocations
        async with InfrahubMultiLock(lock_registry=lock.registry, locks=lock_names, metrics=False):
            if db.is_transaction:
                obj = await cls.mutate_update_object(
                    db=db,
                    info=info,
                    data=data,
                    branch=branch,
                    obj=obj,
                    skip_uniqueness_check=skip_uniqueness_check,
                    sent_fields=sent_fields,
                )

                result = await cls.mutate_update_to_graphql(db=db, info=info, obj=obj)
                return obj, result

            async with db.start_transaction() as dbt:
                obj = await cls.mutate_update_object(
                    db=dbt,
                    info=info,
                    data=data,
                    branch=branch,
                    obj=obj,
                    skip_uniqueness_check=skip_uniqueness_check,
                    sent_fields=sent_fields,
                )

                result = await cls.mutate_update_to_graphql(db=dbt, info=info, obj=obj)
                return obj, result

    @classmethod
    @retry_db_transaction(name="object_update")
    async def mutate_update(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        database: InfrahubDatabase | None = None,
        node: Node | None = None,
        sent_fields: Collection[str] | None = None,
    ) -> tuple[Node, Self]:
        graphql_context: GraphqlContext = info.context
        db = database or graphql_context.db

        obj = node or await NodeManager.find_object(
            db=db, kind=cls._meta.active_schema.kind, id=data.get("id"), hfid=data.get("hfid"), branch=branch
        )
        obj, result = await cls._call_mutate_update(
            info=info, data=data, db=db, branch=branch, obj=obj, sent_fields=sent_fields
        )

        return obj, result

    @classmethod
    async def mutate_update_object(
        cls,
        db: InfrahubDatabase,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        obj: Node,
        skip_uniqueness_check: bool = False,
        sent_fields: Collection[str] | None = None,
    ) -> Node:
        """Update `obj` with `data` and run the change check in the transaction of the update.

        Args:
            sent_fields: The names of the input that the user sent, when `data` also holds values that the mutation
                added. Defaults to the keys of `data`.

        """
        graphql_context: GraphqlContext = info.context
        component_registry = get_component_registry()
        node_constraint_runner = await component_registry.get_component(NodeConstraintRunner, db=db, branch=branch)
        owner_states = await parse_owner_input(
            db=db, branch=branch, data=data, schema=obj.get_schema(), node_id=obj.get_id()
        )
        owner_holders = sent_owner_holders(data=data, owner_holders=owner_states)
        previous_ownership = await resolve_sent_owners(
            db=db,
            branch=branch,
            permissions=graphql_context.permissions,
            node_id=obj.get_id(),
            owner_holders=owner_holders,
        )
        # An upsert sends the profiles that the node already has, which does not change its profiles.
        previous_profile_ids = await get_profile_ids(db=db, obj=obj) if PROFILES_RELATIONSHIP_NAME in data else None

        await obj.from_graphql(
            db=db,
            data=data,
            pool_applier=build_attribute_pool_applier(
                profiles_applier=NodeProfilesApplier(
                    db=db, branch=branch, profile_data_reader=ProfileDataReader(db=db, branch=branch)
                ),
                db=db,
                schema_branch=db.schema.get_schema_branch(name=branch.name),
            ),
            user_id=graphql_context.assigned_user_id,
        )
        fields_to_validate = list(data)
        await node_constraint_runner.check(
            node=obj, field_filters=fields_to_validate, skip_uniqueness_check=skip_uniqueness_check
        )

        fields = list(data.keys())
        for field_to_remove in ("id", "hfid"):
            if field_to_remove in fields:
                fields.remove(field_to_remove)

        # A node already holding values from a profile needs the applier either way, so which
        # profiles it is linked to does not have to be read. A request that changes the profiles
        # needs it too, because a removed profile can have set only relationships.
        if PROFILES_RELATIONSHIP_NAME in data or obj.uses_profiles() or await get_profile_ids(db=db, obj=obj):
            node_profiles_applier = NodeProfilesApplier(
                db=db, branch=branch, profile_data_reader=ProfileDataReader(db=db, branch=branch)
            )
            updated_field_names = await node_profiles_applier.apply_profiles(
                node=obj,
                profiles_changed=PROFILES_RELATIONSHIP_NAME in data,
                previous_profile_ids=previous_profile_ids,
            )
            await node_profiles_applier.check_sent_sources(node=obj, owner_states=owner_states)
            fields += updated_field_names
            # The sources that the user sends replace the list that a profile gives.
            stored_states = {**node_profiles_applier.pop_source_states(node=obj), **owner_states}
        else:
            await NodeProfilesApplier(
                db=db, branch=branch, profile_data_reader=ProfileDataReader(db=db, branch=branch)
            ).check_sent_sources(node=obj, owner_states=owner_states)
            stored_states = owner_states
        # The values and the owners get one time, so a read at the time of the values finds the new owners.
        at = Timestamp()
        await obj.save(db=db, fields=fields, user_id=graphql_context.assigned_user_id, at=at)
        await store_owner_states(
            db=db,
            branch=branch,
            node=obj,
            owner_states=stored_states,
            user_id=graphql_context.assigned_user_id,
            at=at,
        )
        await run_change_check(
            db=db,
            branch=branch,
            permissions=graphql_context.permissions,
            collect=lambda collector: collector.node_change(
                changelog=obj.node_changelog,
                fields=set(data) if sent_fields is None else sent_fields,
                action=PermissionAction.UPDATE,
                owner_holders=owner_holders,
                previous_ownership=previous_ownership,
            ),
        )

        return obj

    @classmethod
    async def mutate_update_to_graphql(
        cls,
        db: InfrahubDatabase,
        info: GraphQLResolveInfo,
        obj: Node,
    ) -> Self:
        fields_object = extract_graphql_fields(info=info)
        fields_object = fields_object.get("object", {})
        result: dict[str, Any] = {"ok": True}
        if fields_object:
            result["object"] = await obj.to_graphql(db=db, fields=fields_object)
        return cls(**result)

    @classmethod
    @retry_db_transaction(name="object_upsert")
    async def mutate_upsert(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
        node_getter_default_filter: MutationNodeGetterByDefaultFilter,
        database: InfrahubDatabase | None = None,
        file_processor: FileUploadProcessor | None = None,
    ) -> UpsertResult:
        """First, check whether payload contains data identifying the node, such as id, hfid, or relevant fields for.

        default_filter. If not, we will try to create the node, but this creation might fail if payload contains
        hfid fields (not `hfid` field itself) that would match an existing node in the database. In that case,
        we would update the node without rerunning uniqueness constraint.

        Raises:
            NodeNotFoundError: When an existing node matched by HFID cannot be retrieved on the current branch.
            RuntimeError: When more than one node matches the same human-friendly ID.

        """
        schema = cls._meta.active_schema
        schema_name = schema.kind

        graphql_context: GraphqlContext = info.context
        db = database or graphql_context.db
        dict_data = dict(data)
        node = None
        file_stored = False

        if "id" in dict_data:
            node = await NodeManager.get_one(
                db=db,
                id=dict_data["id"],
                kind=schema_name,
                branch=branch,
                include_metadata=MetadataOptions.LINKED_NODES | MetadataOptions.TRACKING_POOL,
                raise_on_error=True,
            )
            file_stored = await cls._process_file(file_processor=file_processor, data=data, node=node)
            updated_obj, mutation = await cls._call_mutate_update(
                info=info,
                data=data,
                db=db,
                branch=branch,
                obj=node,
            )
            return UpsertResult(node=updated_obj, mutation=mutation, created=False, file_stored=file_stored)

        if not schema.human_friendly_id and schema.default_filter is not None:
            node = await node_getter_default_filter.get_node(node_schema=schema, data=data, branch=branch)

        if "hfid" in data:
            node = await NodeManager.get_one_by_hfid(
                db=db,
                hfid=dict_data["hfid"],
                kind=schema_name,
                branch=branch,
                include_metadata=MetadataOptions.LINKED_NODES | MetadataOptions.TRACKING_POOL,
            )

        file_stored = await cls._process_file(file_processor=file_processor, data=data, node=node)

        if node is not None:
            updated_obj, mutation = await cls._call_mutate_update(
                info=info,
                data=data,
                db=db,
                branch=branch,
                obj=node,
            )
            return UpsertResult(node=updated_obj, mutation=mutation, created=False, file_stored=file_stored)

        try:
            # This is a hack to avoid sitatuions where a node has an attribute or relationship called "pop"
            # which would have overridden the `pop` method of the InputObjectType object and as such would have
            # caused an error when trying to call `data.pop("hfid", None)`.
            # TypeError: 'NoneType' object is not callable
            data._pop = dict.pop.__get__(data, dict)
            data._pop("hfid", None)  # `hfid` is invalid for creation.
            created_obj, mutation = await cls.mutate_create(info=info, data=data, branch=branch)
            return UpsertResult(node=created_obj, mutation=mutation, created=True, file_stored=file_stored)
        except HFIDViolatedError as exc:
            # Only the HFID constraint has been violated, it means the node exists and we can update without rerunning constraints
            if len(exc.matching_nodes_ids) > 1:
                raise RuntimeError(f"Multiple {schema_name} nodes have the same hfid") from exc
            node_id = next(iter(exc.matching_nodes_ids))

            try:
                node = await NodeManager.get_one(
                    db=db,
                    id=node_id,
                    kind=schema_name,
                    branch=branch,
                    include_metadata=MetadataOptions.LINKED_NODES | MetadataOptions.TRACKING_POOL,
                    raise_on_error=True,
                )
            except NodeNotFoundError as exc:
                if branch.is_default:
                    raise
                raise NodeNotFoundError(
                    node_type=exc.node_type,
                    identifier=exc.identifier,
                    branch_name=branch.name,
                    message=(
                        f"Node {exc.identifier} / {exc.node_type} uses this human-friendly ID, but does not exist on"
                        f" this branch. Please rebase this branch to access {exc.identifier} / {exc.node_type}"
                    ),
                ) from exc

            # Node was found via HFID violation - handle file idempotency
            # File may have been stored when we thought we were creating a new node.
            # If checksums match, delete the duplicate and preserve the original.
            if (
                file_processor
                and file_stored
                and InfrahubKind.FILEOBJECT in node.get_schema().inherit_from
                and node.checksum.value == file_processor.metadata.checksum
            ):
                file_processor.delete_file()
                file_stored = False
                for key in ("file_name", "checksum", "file_size", "file_type", "storage_id"):
                    data._pop(key, None)

            updated_obj, mutation = await cls._call_mutate_update(
                info=info,
                data=data,
                db=db,
                branch=branch,
                obj=node,
                skip_uniqueness_check=True,
            )
            return UpsertResult(node=updated_obj, mutation=mutation, created=False, file_stored=file_stored)

    @classmethod
    async def _delete_obj(cls, graphql_context: GraphqlContext, branch: Branch, obj: Node) -> list[Node]:
        db = graphql_context.db
        async with db.start_transaction() as dbt:
            deleted = await NodeManager.delete(
                db=dbt,
                branch=branch,
                nodes=[obj],
                user_id=graphql_context.assigned_user_id,
                before_delete=check_delete(branch=branch, permissions=graphql_context.permissions, requested=obj),
            )
        deleted_str = ", ".join([f"{d.get_kind()}({d.get_id()})" for d in deleted])
        log.info(f"nodes deleted: {deleted_str}")
        return deleted

    @classmethod
    @retry_db_transaction(name="object_delete")
    async def mutate_delete(
        cls,
        info: GraphQLResolveInfo,
        data: InputObjectType,
        branch: Branch,
    ) -> DeleteResult:
        graphql_context: GraphqlContext = info.context

        obj = await NodeManager.find_object(
            db=graphql_context.db,
            kind=cls._meta.active_schema.kind,
            id=data.get("id"),
            hfid=data.get("hfid"),
            branch=branch,
        )

        deleted = await cls._delete_obj(graphql_context=graphql_context, branch=branch, obj=obj)

        ok = True

        return DeleteResult(node=obj, mutation=cls(ok=ok), deleted_nodes=deleted)


class InfrahubMutation(InfrahubMutationMixin, Mutation):
    @classmethod
    def __init_subclass_with_meta__(
        cls,
        schema: NodeSchema | GenericSchema | ProfileSchema | TemplateSchema | None = None,
        _meta: InfrahubMutationOptions | None = None,
        **options: dict[str, Any],
    ) -> None:
        # Make sure schema is a valid NodeSchema Node Class
        if not isinstance(schema, NodeSchema | GenericSchema | ProfileSchema | TemplateSchema):
            raise ValueError(f"You need to pass a valid NodeSchema in '{cls.__name__}.Meta', received '{schema}'")

        if not _meta:
            _meta = InfrahubMutationOptions(cls)

        _meta.schema = schema

        super().__init_subclass_with_meta__(_meta=_meta, **options)


def _get_data_fields(data: InputObjectType) -> list[str]:
    return [field for field in data.keys() if field not in {"id", "hfid"}]


async def build_graphql_response(info: GraphQLResolveInfo, db: InfrahubDatabase, obj: Node) -> dict:
    fields = await extract_fields_first_node(info)
    result: dict[str, Any] = {"ok": True}
    if "object" in fields:
        result["object"] = await obj.to_graphql(db=db, fields=fields.get("object", {}))
    return result

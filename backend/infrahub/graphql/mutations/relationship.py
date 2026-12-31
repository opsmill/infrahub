from __future__ import annotations

from enum import StrEnum
from typing import TYPE_CHECKING, Self

from graphene import Boolean, Field, InputField, InputObjectType, List, Mutation, NonNull, String
from infrahub_sdk.utils import compare_lists
from opentelemetry import trace

from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.changelog.builder import build_node_label_loader, build_relationship_changelog_getter
from infrahub.core.changelog.models import NodeChangelog
from infrahub.core.constants import (
    PROFILES_RELATIONSHIP_NAME,
    InfrahubKind,
    MetadataOptions,
    PermissionAction,
    PermissionDecision,
    RelationshipCardinality,
)
from infrahub.core.manager import NodeManager
from infrahub.core.query.node import NodeGetKindQuery
from infrahub.core.query.relationship import (
    RelationshipGetPeerQuery,
    RelationshipPeerData,
)
from infrahub.core.relationship import Relationship
from infrahub.core.relationship.constraints.profiles_removal import RelationshipProfileRemovalConstraint
from infrahub.core.schema import NodeSchema, ProfileSchema
from infrahub.core.timestamp import Timestamp
from infrahub.database import InfrahubDatabase, retry_db_transaction
from infrahub.dependencies.registry import get_component_registry
from infrahub.events import EventMeta, InfrahubEvent
from infrahub.events.affected_nodes import AffectedNodesBuilder
from infrahub.events.group_action import GroupMemberAddedEvent, GroupMemberRemovedEvent
from infrahub.events.models import EventNode
from infrahub.events.node_action import NodeUpdatedEvent
from infrahub.exceptions import NodeNotFoundError, ValidationError
from infrahub.graphql.context import apply_external_context
from infrahub.graphql.field_extractor import extract_graphql_fields
from infrahub.graphql.mutations.main import send_mutation_events
from infrahub.graphql.mutations.report import MutationReporter, RequestedNodeOutcome, selected_report_fields
from infrahub.graphql.types.context import ContextInput
from infrahub.graphql.types.mutation_report import InfrahubAffectedNode, InfrahubNodeMutationAction, report_to_payload
from infrahub.groups.ancestors import collect_ancestors
from infrahub.log import get_logger
from infrahub.permissions import get_global_permission_for_kind
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.node_applier import NodeProfilesApplier, clear_profile_sources
from infrahub.profiles.submission import submit_profile_refresh
from infrahub.utils import log_exception_guard

from ..types import RelatedNodeInput
from .main import run_change_check
from .profile import PROFILE_PEER_RELATIONSHIP_NAMES

if TYPE_CHECKING:
    from collections.abc import Iterable

    from graphql import GraphQLResolveInfo

    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.relationship import RelationshipManager
    from infrahub.core.schema.relationship_schema import RelationshipSchema

    from ..initialization import GraphqlContext

log = get_logger()


RELATIONSHIP_PEERS_TO_IGNORE = [InfrahubKind.NODE]


class GroupUpdateType(StrEnum):
    NONE = "none"
    MEMBERS = "members"
    MEMBER_OF_GROUPS = "member_of_groups"


class RelationshipNodesInput(InputObjectType):
    id = InputField(String(required=True), description="ID of the node at the source of the relationship")
    name = InputField(String(required=True), description="Name of the relationship to add or remove nodes")
    nodes = InputField(
        List(of_type=RelatedNodeInput), description="List of nodes to add or remove to the relationships"
    )


async def _build_relationship_add_events(
    *,
    graphql_context: GraphqlContext,
    group_event_type: GroupUpdateType,
    source: Node,
    peers: list[EventNode],
    node_changelog: NodeChangelog,
) -> list[InfrahubEvent] | None:
    """Build the events of an add-relationship mutation.

    Builds a single event shape based on ``group_event_type``:
    - ``MEMBERS``: one group member added event for the source group.
    - ``MEMBER_OF_GROUPS``: one group member added event per peer group.
    - otherwise: a node updated event for the source plus one per
      downstream relationship changelog.

    Returns None when the GraphQL context lacks background/service/account_session,
    so the request cannot send events, and an empty list when ``node_changelog`` has no changes.
    """
    if not (graphql_context.background and graphql_context.account_session and graphql_context.service):
        return None
    if not node_changelog.has_changes:
        return []

    event_context = graphql_context.to_event_context()

    if group_event_type == GroupUpdateType.MEMBERS:
        ancestors = await collect_ancestors(
            db=graphql_context.db,
            branch=graphql_context.branch,
            node_kind=source.get_schema().kind,
            node_id=source.id,
        )
        return [
            GroupMemberAddedEvent(
                node_id=source.id,
                kind=source.get_schema().kind,
                members=peers,
                ancestors=ancestors,
                meta=EventMeta(branch=graphql_context.branch, context=event_context),
            )
        ]

    if group_event_type == GroupUpdateType.MEMBER_OF_GROUPS:
        group_events: list[InfrahubEvent] = []
        group_ids = [node.id for node in peers]
        async with graphql_context.db.start_session() as db:
            node_kind_query = await NodeGetKindQuery.init(db=db, branch=graphql_context.branch, ids=group_ids)
            await node_kind_query.execute(db=db)
            node_kind_map = await node_kind_query.get_node_kind_map()

            for node_id, node_kind in node_kind_map.items():
                ancestors = await collect_ancestors(
                    db=graphql_context.db, branch=graphql_context.branch, node_kind=node_kind, node_id=node_id
                )
                group_events.append(
                    GroupMemberAddedEvent(
                        node_id=node_id,
                        kind=node_kind,
                        ancestors=ancestors,
                        members=[EventNode(id=source.get_id(), kind=source.get_kind())],
                        meta=EventMeta(branch=graphql_context.branch, context=event_context),
                    )
                )
        return group_events

    return await _build_source_updated_events(
        graphql_context=graphql_context, source=source, node_changelog=node_changelog
    )


async def _build_relationship_remove_events(
    *,
    graphql_context: GraphqlContext,
    group_event_type: GroupUpdateType,
    source: Node,
    peers: list[EventNode],
    node_changelog: NodeChangelog,
) -> list[InfrahubEvent] | None:
    """Build the events of a remove-relationship mutation.

    Builds a single event shape based on ``group_event_type``:
    - ``MEMBERS``: one group member removed event for the source group.
    - ``MEMBER_OF_GROUPS``: one group member removed event per peer group.
    - otherwise: a node updated event for the source plus one per
      downstream relationship changelog.

    Returns None when the GraphQL context lacks background/service/account_session,
    so the request cannot send events, and an empty list when ``node_changelog`` has no changes.
    """
    if not (graphql_context.background and graphql_context.account_session and graphql_context.service):
        return None
    if not node_changelog.has_changes:
        return []

    event_context = graphql_context.to_event_context()

    if group_event_type == GroupUpdateType.MEMBERS:
        ancestors = await collect_ancestors(
            db=graphql_context.db,
            branch=graphql_context.branch,
            node_kind=source.get_schema().kind,
            node_id=source.id,
        )
        return [
            GroupMemberRemovedEvent(
                node_id=source.id,
                kind=source.get_schema().kind,
                members=peers,
                ancestors=ancestors,
                meta=EventMeta(branch=graphql_context.branch, context=event_context),
            )
        ]

    if group_event_type == GroupUpdateType.MEMBER_OF_GROUPS:
        group_events: list[InfrahubEvent] = []
        group_ids = [node.id for node in peers]
        async with graphql_context.db.start_session() as db:
            node_kind_query = await NodeGetKindQuery.init(db=db, branch=graphql_context.branch, ids=group_ids)
            await node_kind_query.execute(db=db)
            node_kind_map = await node_kind_query.get_node_kind_map()

            for node_id, node_kind in node_kind_map.items():
                await collect_ancestors(
                    db=graphql_context.db, branch=graphql_context.branch, node_kind=node_kind, node_id=node_id
                )
                group_events.append(
                    GroupMemberRemovedEvent(
                        node_id=node_id,
                        kind=node_kind,
                        members=[EventNode(id=source.get_id(), kind=source.get_kind())],
                        meta=EventMeta(branch=graphql_context.branch, context=event_context),
                    )
                )
        return group_events

    return await _build_source_updated_events(
        graphql_context=graphql_context, source=source, node_changelog=node_changelog
    )


async def _build_source_updated_events(
    graphql_context: GraphqlContext, source: Node, node_changelog: NodeChangelog
) -> list[InfrahubEvent]:
    """Build the updated event of the source node and one updated event per downstream relationship changelog."""
    main_event = NodeUpdatedEvent(
        kind=source.get_schema().kind,
        node_id=source.id,
        changelog=node_changelog,
        fields=node_changelog.updated_fields,
        meta=EventMeta(branch=graphql_context.branch, context=graphql_context.to_event_context()),
    )
    relationship_changelogs = build_relationship_changelog_getter(db=graphql_context.db, branch=graphql_context.branch)
    downstream_changelogs = await relationship_changelogs.get_changelogs(primary_changelog=node_changelog)

    events: list[InfrahubEvent] = [main_event]
    events.extend(
        NodeUpdatedEvent(
            kind=downstream_changelog.node_kind,
            node_id=downstream_changelog.node_id,
            changelog=downstream_changelog,
            fields=downstream_changelog.updated_fields,
            meta=EventMeta.from_parent(parent=main_event),
        )
        for downstream_changelog in downstream_changelogs
    )
    return events


def _relationship_outcome(node_changelog: NodeChangelog) -> RequestedNodeOutcome:
    return RequestedNodeOutcome.UPDATED if node_changelog.has_changes else RequestedNodeOutcome.UNCHANGED


def _label_group_source_changelog(
    group_event_type: GroupUpdateType, node_changelog: NodeChangelog, source: Node
) -> NodeChangelog:
    """Return a copy of the source changelog with the HFID the loaded source node holds, in a group mutation.

    A group mutation sends no node event, so this copy labels the source node; a copy leaves the queued events as sent.
    """
    if group_event_type == GroupUpdateType.NONE:
        return node_changelog
    return node_changelog.model_copy(update={"hfid": source.get_materialized_hfid()})


async def _enrich_emitted_changelog(
    group_event_type: GroupUpdateType,
    node_changelog: NodeChangelog,
    source: Node,
    relationship_name: str,
    graphql_context: GraphqlContext,
) -> None:
    """Fill the labels of the source changelog when the mutation emits it as a node event."""
    # Group mutations emit group events, which carry no node changelog.
    if group_event_type != GroupUpdateType.NONE or not node_changelog.has_changes:
        return
    await _enrich_source_changelog(
        node_changelog=node_changelog,
        source=source,
        relationship_name=relationship_name,
        db=graphql_context.db,
        branch=graphql_context.branch,
    )


async def _enrich_source_changelog(
    node_changelog: NodeChangelog, source: Node, relationship_name: str, db: InfrahubDatabase, branch: Branch
) -> None:
    """Fill the source node's HFID and display label on its changelog.

    A relationship the HFID or display label reads changes the labels without updating their stored
    values, so both are computed from the node as reloaded after the write. The profiles relationship
    rewrites the attributes the labels read and stores the new labels, so both are read from storage.
    Otherwise the labels the loaded node holds are current: the changelog takes the HFID the node
    holds, and an HFID it does not hold is read with the peers' labels when the event is built. A
    read failure leaves the changelog values unchanged and does not raise.
    """
    with trace.get_tracer(__name__).start_as_current_span("changelog.enrich_source") as span:
        span.set_attribute("changelog.node_kind", source.get_kind())
        if source.has_label_depending_on_relationship(name=relationship_name):
            span.set_attribute("changelog.label_source", "reload")
            with log_exception_guard(log, "Changelog label enrichment failed; changelog will omit labels"):
                refreshed = await NodeManager.get_one(db=db, id=source.get_id(), branch=branch)
                if refreshed is not None:
                    await refreshed.compute_labels(db=db)
                    node_changelog.hfid = await refreshed.get_hfid(db=db)
                    node_changelog.display_label = await refreshed.get_display_label(db=db)
            return
        if relationship_name == PROFILES_RELATIONSHIP_NAME:
            span.set_attribute("changelog.label_source", "storage")
            loader = build_node_label_loader(db=db, branch=branch)
            labels = await loader.load_labels([source.get_id()])
            if source_labels := labels.get(source.get_id()):
                node_changelog.hfid = source_labels.hfid
                node_changelog.display_label = source_labels.display_label
            return
        span.set_attribute("changelog.label_source", "loaded_node")
        node_changelog.hfid = source.get_materialized_hfid()


async def _check_relationship_change(
    db: InfrahubDatabase,
    graphql_context: GraphqlContext,
    node_changelog: NodeChangelog,
    relationship_name: str,
    peers: dict[str, Node],
) -> None:
    """Refuse the links that the mutation added or removed when the change check refuses one of them.

    Raises:
        ChangeRefusedError: When the change check refuses one item or more.

    """
    await run_change_check(
        db=db,
        branch=graphql_context.branch,
        permissions=graphql_context.permissions,
        collect=lambda collector: collector.node_change(
            changelog=node_changelog,
            fields=[relationship_name],
            action=PermissionAction.UPDATE,
            peer_kinds={peer_id: peer.get_kind() for peer_id, peer in peers.items()},
        ),
    )


class RelationshipAdd(Mutation):
    class Arguments:
        data = RelationshipNodesInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()
    action = Field(InfrahubNodeMutationAction)
    affected_nodes = NonNull(List(NonNull(InfrahubAffectedNode)))

    @classmethod
    @retry_db_transaction(name="relationship_add")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: RelationshipNodesInput,
        context: ContextInput | None = None,
    ) -> Self:
        graphql_context: GraphqlContext = info.context
        reporter = MutationReporter(affected_nodes_source=AffectedNodesBuilder())
        selected = selected_report_fields(fields=extract_graphql_fields(info=info))
        relationship_name = str(data.name)

        source = await _validate_node(info=info, data=data)
        nodes = await _validate_peers(info=info, data=data)
        await _validate_permissions(info=info, source_node=source, peers=nodes)
        await _validate_peer_types(info=info, data=data, source_node=source, peers=nodes)
        await _validate_peer_parents(info=info, data=data, source_node=source, peers=nodes)

        # This has to be done after validating the permissions
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        rel_schema = source.get_schema().get_relationship(name=relationship_name)
        display_label = await source.get_display_label(db=graphql_context.db)
        node_changelog = NodeChangelog(
            node_id=source.get_id(), node_kind=source.get_kind(), display_label=display_label
        )
        existing_peers = await _collect_current_peers(
            info=info,
            data=data,
            source_node=source,
            needs_every_peer=rel_schema.cardinality == RelationshipCardinality.ONE,
        )
        _validate_cardinality_add(data=data, rel_schema=rel_schema, existing_peers=existing_peers)

        group_event_type = _get_group_event_type(
            node=source, relationship_schema=rel_schema, relationship_name=relationship_name
        )

        async with graphql_context.db.start_transaction() as db:
            peers: list[EventNode] = []
            relationship_modified = False
            added_peer_ids: set[str] = set()
            for node_data in data.get("nodes"):
                # Instantiate and resolve a relationship
                # This will take care of allocating a node from a pool if needed
                rel = Relationship(
                    schema=rel_schema, branch=graphql_context.branch, source_kind=source.get_kind(), node=source
                )
                await rel.new(db=db, data=node_data)
                await rel.resolve(db=db, user_id=graphql_context.assigned_user_id)
                # Save it only if it does not exist
                if rel.get_peer_id() not in existing_peers:
                    if group_event_type != GroupUpdateType.NONE:
                        peers.append(EventNode(id=rel.get_peer_id(), kind=nodes[rel.get_peer_id()].get_kind()))
                    node_changelog.create_relationship(relationship=rel)
                    # A relationship that holds only the id of its peer reads the peer from the database on save.
                    if peer := nodes.get(rel.get_peer_id()):
                        rel.set_peer(value=peer)
                    await rel.save(db=db, user_id=graphql_context.assigned_user_id)
                    # The save creates nothing when another request deleted the peer after the validation read.
                    if not rel.id:
                        raise NodeNotFoundError(
                            branch_name=graphql_context.branch.name,
                            node_type=rel_schema.peer,
                            identifier=rel.get_peer_id(),
                        )
                    added_peer_ids.add(rel.get_peer_id())
                    relationship_modified = True
            await _check_relationship_change(
                db=db,
                graphql_context=graphql_context,
                node_changelog=node_changelog,
                relationship_name=relationship_name,
                peers=nodes,
            )

            # peers that need to have their profile source cleared
            profile_sourced_peers = [peer for peer in existing_peers.values() if peer.is_from_profile]
            profile_changelog = await _update_source_profile_values(
                db=db,
                branch=graphql_context.branch,
                source=source,
                relationship_name=relationship_name,
                rel_schema=rel_schema,
                relationship_modified=relationship_modified,
                profile_sourced_peers=profile_sourced_peers,
                profile_ids=_profile_ids(peers=existing_peers.values()),
                user_id=graphql_context.assigned_user_id,
                node_changelog=node_changelog,
            )
            _add_profile_changes(node_changelog=node_changelog, profile_changelog=profile_changelog)

        await _enrich_emitted_changelog(
            group_event_type=group_event_type,
            node_changelog=node_changelog,
            source=source,
            relationship_name=relationship_name,
            graphql_context=graphql_context,
        )

        events = await _build_relationship_add_events(
            graphql_context=graphql_context,
            group_event_type=group_event_type,
            source=source,
            peers=peers,
            node_changelog=node_changelog,
        )
        send_mutation_events(graphql_context=graphql_context, events=events)
        await _submit_profile_peers_refresh(
            graphql_context=graphql_context,
            source=source,
            relationship_name=relationship_name,
            peer_ids=added_peer_ids,
        )

        known_changelog = (
            _label_group_source_changelog(
                group_event_type=group_event_type, node_changelog=node_changelog, source=source
            )
            if selected.affected_nodes
            else node_changelog
        )
        report = reporter.report(
            selected=selected,
            outcome=_relationship_outcome(node_changelog=node_changelog),
            events=events,
            known_changelogs=[known_changelog],
        )
        return cls(ok=True, **report_to_payload(report=report))


class RelationshipRemove(Mutation):
    class Arguments:
        data = RelationshipNodesInput(required=True)
        context = ContextInput(required=False)

    ok = Boolean()
    action = Field(InfrahubNodeMutationAction)
    affected_nodes = NonNull(List(NonNull(InfrahubAffectedNode)))

    @classmethod
    @retry_db_transaction(name="relationship_remove")
    async def mutate(
        cls,
        root: dict,  # noqa: ARG003
        info: GraphQLResolveInfo,
        data: RelationshipNodesInput,
        context: ContextInput | None = None,
    ) -> Self:
        graphql_context: GraphqlContext = info.context
        reporter = MutationReporter(affected_nodes_source=AffectedNodesBuilder())
        selected = selected_report_fields(fields=extract_graphql_fields(info=info))
        relationship_name = str(data.name)

        source = await _validate_node(info=info, data=data)
        nodes = await _validate_peers(info=info, data=data)
        await _validate_permissions(info=info, source_node=source, peers=nodes)
        await _validate_peer_types(info=info, data=data, source_node=source, peers=nodes)

        # This has to be done after validating the permissions
        await apply_external_context(graphql_context=graphql_context, context_input=context)

        rel_schema = source.get_schema().get_relationship(name=relationship_name)
        display_label: str = await source.get_display_label(db=graphql_context.db) or ""
        node_changelog = NodeChangelog(
            node_id=source.get_id(), node_kind=source.get_kind(), display_label=display_label
        )
        existing_peers = await _collect_current_peers(
            info=info,
            data=data,
            source_node=source,
            needs_every_peer=not rel_schema.optional
            or (source.get_schema().is_profile_schema and relationship_name not in PROFILE_PEER_RELATIONSHIP_NAMES),
        )
        _validate_optional_remove(data=data, rel_schema=rel_schema, existing_peers=existing_peers)
        _validate_peer_mandatory_remove(data=data, rel_schema=rel_schema, peers=nodes, existing_peers=existing_peers)
        removed_peer_ids = {
            str(node_data.get("id")) for node_data in data.get("nodes") if node_data.get("id") in existing_peers
        }
        await _validate_profile_removal(
            graphql_context=graphql_context,
            source=source,
            relationship_name=relationship_name,
            removed_peer_ids=removed_peer_ids,
            existing_peer_ids=set(existing_peers),
        )
        group_event_type = _get_group_event_type(
            node=source, relationship_schema=rel_schema, relationship_name=relationship_name
        )

        async with graphql_context.db.start_transaction() as db:
            peers: list[EventNode] = []
            relationship_modified = False

            for node_data in data.get("nodes"):
                if node_data.get("id") in existing_peers:
                    # TODO once https://github.com/opsmill/infrahub/issues/792 has been fixed
                    # we should use RelationshipDeleteQuery to delete the relationship
                    # it would be more query efficient
                    rel = Relationship(
                        schema=rel_schema, branch=graphql_context.branch, source_kind=source.get_kind(), node=source
                    )
                    rel.load(db=db, data=existing_peers[node_data.get("id")])
                    if group_event_type != GroupUpdateType.NONE:
                        peers.append(EventNode(id=rel.get_peer_id(), kind=nodes[rel.get_peer_id()].get_kind()))
                    node_changelog.delete_relationship(relationship=rel)
                    await rel.delete(db=db, user_id=graphql_context.assigned_user_id)
                    relationship_modified = True
            await _check_relationship_change(
                db=db,
                graphql_context=graphql_context,
                node_changelog=node_changelog,
                relationship_name=relationship_name,
                peers=nodes,
            )

            # remaining peers that need to have their profile source cleared
            profile_sourced_peers = [
                peer
                for peer_id, peer in existing_peers.items()
                if peer.is_from_profile and peer_id not in removed_peer_ids
            ]
            profile_changelog = await _update_source_profile_values(
                db=db,
                branch=graphql_context.branch,
                source=source,
                relationship_name=relationship_name,
                rel_schema=rel_schema,
                relationship_modified=relationship_modified,
                profile_sourced_peers=profile_sourced_peers,
                # The removed peers also name the profiles whose list the relationship holds.
                profile_ids=_profile_ids(peers=existing_peers.values()),
                user_id=graphql_context.assigned_user_id,
                node_changelog=node_changelog,
            )
            _add_profile_changes(node_changelog=node_changelog, profile_changelog=profile_changelog)

        await _enrich_emitted_changelog(
            group_event_type=group_event_type,
            node_changelog=node_changelog,
            source=source,
            relationship_name=relationship_name,
            graphql_context=graphql_context,
        )

        events = await _build_relationship_remove_events(
            graphql_context=graphql_context,
            group_event_type=group_event_type,
            source=source,
            peers=peers,
            node_changelog=node_changelog,
        )
        send_mutation_events(graphql_context=graphql_context, events=events)

        await _submit_profile_peers_refresh(
            graphql_context=graphql_context,
            source=source,
            relationship_name=relationship_name,
            peer_ids=removed_peer_ids,
        )

        known_changelog = (
            _label_group_source_changelog(
                group_event_type=group_event_type, node_changelog=node_changelog, source=source
            )
            if selected.affected_nodes
            else node_changelog
        )
        report = reporter.report(
            selected=selected,
            outcome=_relationship_outcome(node_changelog=node_changelog),
            events=events,
            known_changelogs=[known_changelog],
        )
        return cls(ok=True, **report_to_payload(report=report))


async def _validate_node(info: GraphQLResolveInfo, data: RelationshipNodesInput) -> Node:
    graphql_context: GraphqlContext = info.context
    input_id = str(data.id)
    relationship_name = str(data.name)

    if not (
        source := await NodeManager.get_one(
            db=graphql_context.db,
            id=input_id,
            branch=graphql_context.branch,
            include_metadata=MetadataOptions.NONE,
        )
    ):
        raise NodeNotFoundError(node_type="node", identifier=input_id, branch_name=graphql_context.branch.name)

    if relationship_name not in source.get_schema().relationship_names:
        raise ValidationError({"name": f"'{relationship_name}' is not a valid relationship for '{source.get_kind()}'"})

    rel_schema = source.get_schema().get_relationship(name=relationship_name)
    if rel_schema.read_only:
        # These mutations should never be allowed to update read-only relationships, as those typically
        # have custom code tied to them such as the approved_by relationship of a CoreProposedChange.
        raise ValidationError({source.get_kind(): f"'{relationship_name}' is a read-only relationship"})

    return source


async def _validate_peers(info: GraphQLResolveInfo, data: RelationshipNodesInput) -> dict[str, Node]:
    graphql_context: GraphqlContext = info.context

    # Query the node in the database and validate that all of them exist and are if the correct kind
    node_ids: list[str] = [node_data["id"] for node_data in data.get("nodes") if "id" in node_data]
    nodes = await NodeManager.get_many(
        db=graphql_context.db, ids=node_ids, fields={"display_label": None}, branch=graphql_context.branch
    )
    _, _, in_list2 = compare_lists(list1=list(nodes.keys()), list2=node_ids)
    if in_list2:
        for node_id in in_list2:
            raise ValidationError(f"{node_id!r}: Unable to find the node in the database.")
    return nodes


async def _validate_permissions(info: GraphQLResolveInfo, source_node: Node, peers: dict[str, Node]) -> None:
    graphql_context: GraphqlContext = info.context

    if graphql_context.account_session:
        impacted_schemas = {node.get_schema() for node in [source_node] + list(peers.values())}
        required_permissions: list[GlobalPermission | ObjectPermission] = []
        decision = (
            PermissionDecision.ALLOW_DEFAULT.value
            if graphql_context.branch.is_default
            else PermissionDecision.ALLOW_OTHER.value
        )

        for impacted_schema in impacted_schemas:
            global_action = get_global_permission_for_kind(schema=impacted_schema)

            if global_action:
                required_permissions.append(GlobalPermission(action=global_action, decision=decision))
            else:
                required_permissions.append(
                    ObjectPermission(
                        namespace=impacted_schema.namespace,
                        name=impacted_schema.name,
                        action=PermissionAction.UPDATE.value,
                        decision=decision,
                    )
                )

        # The mutation calls the change check for the links that it adds or removes.
        graphql_context.active_permissions.raise_for_permissions(
            permissions=required_permissions, change_check_gets_every_write=True
        )


async def _validate_peer_types(
    info: GraphQLResolveInfo, data: RelationshipNodesInput, source_node: Node, peers: dict[str, Node]
) -> None:
    graphql_context: GraphqlContext = info.context
    relationship_name = str(data.name)
    input_id = str(data.id)
    rel_schema = source_node.get_schema().get_relationship(name=relationship_name)
    for node_id, node in peers.items():
        if rel_schema.peer in RELATIONSHIP_PEERS_TO_IGNORE:
            continue
        if rel_schema.peer not in node.get_labels():
            raise ValidationError(f"{node_id!r} {node.get_kind()!r} is not a valid peer for '{rel_schema.peer}'")

        peer_relationships = [rel for rel in node.get_schema().relationships if rel.identifier == rel_schema.identifier]
        if (
            rel_schema.identifier
            and len(peer_relationships) == 1
            and peer_relationships[0].cardinality == RelationshipCardinality.ONE
        ):
            peer_relationship: RelationshipManager = getattr(node, peer_relationships[0].name)
            if (peer := await peer_relationship.get_peer(db=graphql_context.db)) and peer.id != input_id:
                raise ValidationError(
                    f"{node_id!r} {node.get_kind()!r} is already related to another peer on '{peer_relationships[0].name}'"
                )


async def _validate_peer_parents(
    info: GraphQLResolveInfo, data: RelationshipNodesInput, source_node: Node, peers: dict[str, Node]
) -> None:
    relationship_name = str(data.name)
    rel_schema = source_node.get_schema().get_relationship(name=relationship_name)
    if not rel_schema.common_parent:
        return

    graphql_context: GraphqlContext = info.context

    source_node_parent = await source_node.get_parent_relationship_peer(
        db=graphql_context.db, name=rel_schema.common_parent
    )
    if not source_node_parent:
        # If the schema is properly validated we are not expecting this to happen
        raise ValidationError(f"Node {source_node.id} ({source_node.get_kind()!r}) does not have a parent peer")

    parents: set[str] = {source_node_parent.id}
    for peer in peers.values():
        peer_parent = await peer.get_parent_relationship_peer(db=graphql_context.db, name=rel_schema.common_parent)
        if not peer_parent:
            # If the schema is properly validated we are not expecting this to happen
            raise ValidationError(f"Peer {peer.id} ({peer.get_kind()!r}) does not have a parent peer")
        parents.add(peer_parent.id)

    if len(parents) > 1:
        raise ValidationError(
            f"Cannot relate {source_node.id!r} to '{relationship_name}' peers that do not have the same parent"
        )


async def _collect_current_peers(
    info: GraphQLResolveInfo, data: RelationshipNodesInput, source_node: Node, needs_every_peer: bool
) -> dict[str, RelationshipPeerData]:
    """Return the current peers that the mutation names and those whose source is, or was, a profile, by id.

    Every current peer is returned when a check needs them all, or when the mutation names a peer without its id.
    """
    graphql_context: GraphqlContext = info.context
    relationship_name = str(data.name)

    rel_schema = source_node.get_schema().get_relationship(name=relationship_name)

    filters: dict[str, list[str]] = {}
    peer_ids = [node_data.get("id") for node_data in data.get("nodes")]
    if not needs_every_peer and all(peer_ids):
        filters[f"{relationship_name}__ids"] = peer_ids

    # The nodes that are already present in the db
    # include SOURCE metadata for handling profile-sourcing updates if necessary
    query = await RelationshipGetPeerQuery.init(
        db=graphql_context.db,
        filters=filters,
        source=source_node,
        rel=Relationship(
            schema=rel_schema, branch=graphql_context.branch, source_kind=source_node.get_kind(), node=source_node
        ),
        include_metadata=MetadataOptions.SOURCE,
        include_profile_peers=rel_schema.support_profiles,
    )
    await query.execute(db=graphql_context.db)
    return {str(peer.peer_id): peer for peer in query.get_peers()}


def _validate_cardinality_add(
    data: RelationshipNodesInput, rel_schema: RelationshipSchema, existing_peers: dict[str, RelationshipPeerData]
) -> None:
    if rel_schema.cardinality != RelationshipCardinality.ONE:
        return
    if existing_peers:
        raise ValidationError(f"'{rel_schema.name}' is a cardinality-one relationship and already has a peer")
    if len(data.get("nodes")) > 1:
        raise ValidationError(
            f"'{rel_schema.name}' is a cardinality-one relationship and cannot be assigned more than one peer"
        )


def _validate_optional_remove(
    data: RelationshipNodesInput,
    rel_schema: RelationshipSchema,
    existing_peers: dict[str, RelationshipPeerData],
) -> None:
    if rel_schema.optional is True:
        return
    peers_to_remove = {node_data.get("id") for node_data in data.get("nodes") if node_data.get("id")}
    remaining = set(existing_peers.keys()) - peers_to_remove
    if not remaining:
        raise ValidationError({"name": f"'{rel_schema.name}' is a mandatory relationship and cannot be fully removed"})


def _validate_peer_mandatory_remove(
    data: RelationshipNodesInput,
    rel_schema: RelationshipSchema,
    peers: dict[str, Node],
    existing_peers: dict[str, RelationshipPeerData],
) -> None:
    """Refuse removing a peer whose own side of the relationship is mandatory with cardinality one.

    Raises:
        ValidationError: For the first peer that would be left without its mandatory peer.

    """
    if not rel_schema.identifier:
        return
    for node_data in data.get("nodes"):
        peer_id = node_data.get("id")
        if peer_id not in existing_peers or peer_id not in peers:
            continue
        peer = peers[peer_id]
        # A hierarchy declares parent and children under one identifier, so only the mirrored direction is the peer's side.
        for peer_relationship in peer.get_schema().get_relationships_by_identifier(id=rel_schema.identifier):
            if not peer_relationship.mirrors(rel_schema):
                continue
            if peer_relationship.cardinality == RelationshipCardinality.ONE and peer_relationship.optional is False:
                raise ValidationError(
                    f"{peer_id!r} {peer.get_kind()!r} can't be removed from '{rel_schema.name}':"
                    f" its mandatory relationship '{peer_relationship.name}' would be left empty"
                )


def _get_group_event_type(
    node: Node, relationship_schema: RelationshipSchema, relationship_name: str
) -> GroupUpdateType:
    group_event_type = GroupUpdateType.NONE
    if relationship_schema.identifier == "group_member":
        if "CoreGroup" in node.get_schema().inherit_from and relationship_name == "members":
            # Updating members of a group
            group_event_type = GroupUpdateType.MEMBERS

        elif relationship_name == "member_of_groups":
            # Modifying the membership of the current node
            group_event_type = GroupUpdateType.MEMBER_OF_GROUPS
    return group_event_type


async def _apply_profiles(
    node: Node, db: InfrahubDatabase, branch: Branch, user_id: str, profiles_changed: bool
) -> NodeChangelog | None:
    refreshed_node = await NodeManager.get_one(
        db=db, id=node.get_id(), branch=branch, include_metadata=MetadataOptions.SOURCE, raise_on_error=True
    )
    node_profiles_applier = NodeProfilesApplier(
        db=db, branch=branch, profile_data_reader=ProfileDataReader(db=db, branch=branch)
    )
    updated_fields = await node_profiles_applier.apply_profiles(node=refreshed_node, profiles_changed=profiles_changed)
    if not updated_fields:
        return None
    at = Timestamp()
    await refreshed_node.save(db=db, fields=updated_fields, user_id=user_id, at=at)
    await node_profiles_applier.store_sources(node=refreshed_node, user_id=user_id, at=at)
    return refreshed_node.node_changelog


def _add_profile_changes(node_changelog: NodeChangelog, profile_changelog: NodeChangelog | None) -> None:
    if profile_changelog is None:
        return
    if node_changelog.parent is None and profile_changelog.parent is not None:
        node_changelog.add_parent(parent=profile_changelog.parent)
    for attribute in profile_changelog.attributes.values():
        node_changelog.add_attribute(attribute=attribute)
    for relationship in profile_changelog.relationships.values():
        node_changelog.add_relationship(relationship_changelog=relationship)


async def _detach_relationship_from_profiles(
    db: InfrahubDatabase,
    branch: Branch,
    source: Node,
    rel_schema: RelationshipSchema,
    profile_sourced_peers: list[RelationshipPeerData],
    profile_ids: set[str],
    user_id: str,
    node_changelog: NodeChangelog,
) -> None:
    """Detach a relationship from its profile by clearing the source from its profile-sourced peers.

    A relationship is either entirely profile-sourced or entirely user-defined. A user modification to a
    profile-sourced relationship turns it into a user-defined one: the peers are kept and only their
    profile source is cleared (the relationships are not deleted).

    The peers are passed in already loaded (with source metadata) by the caller so the relationships are
    not re-read.
    """
    for peer_data in profile_sourced_peers:
        rel = Relationship(schema=rel_schema, branch=branch, source_kind=source.get_kind(), node=source)
        rel.load(db=db, data=peer_data)
        rel.clear_source()
        await rel.update(db=db, properties_to_update=["source"], data=peer_data, user_id=user_id)
    await clear_profile_sources(
        db=db,
        branch=branch,
        node=source,
        field_name=rel_schema.name,
        profile_ids=profile_ids,
        user_id=user_id,
        changelog=node_changelog,
    )


def _profile_ids(peers: Iterable[RelationshipPeerData]) -> set[str]:
    return {str(peer.profile_id) for peer in peers if peer.is_from_profile and peer.profile_id}


async def _validate_profile_removal(
    graphql_context: GraphqlContext,
    source: Node,
    relationship_name: str,
    removed_peer_ids: set[str],
    existing_peer_ids: set[str],
) -> None:
    source_schema = source.get_schema()
    if not removed_peer_ids:
        return
    constraint = await get_component_registry().get_component(
        RelationshipProfileRemovalConstraint, db=graphql_context.db, branch=graphql_context.branch
    )
    if relationship_name == "related_nodes" and isinstance(source_schema, ProfileSchema):
        await constraint.validate_related_nodes_removal(
            profile=source, profile_schema=source_schema, node_ids=sorted(removed_peer_ids)
        )
    elif relationship_name == PROFILES_RELATIONSHIP_NAME and isinstance(source_schema, NodeSchema):
        await constraint.validate_node_profiles_removal(
            node=source, node_schema=source_schema, profile_ids=sorted(removed_peer_ids)
        )
    elif (
        isinstance(source_schema, ProfileSchema)
        and relationship_name not in PROFILE_PEER_RELATIONSHIP_NAMES
        and not existing_peer_ids - removed_peer_ids
    ):
        await constraint.validate_profile_peers_removal(
            profile=source, profile_schema=source_schema, rel_name=relationship_name
        )


async def _submit_profile_peers_refresh(
    graphql_context: GraphqlContext, source: Node, relationship_name: str, peer_ids: set[str]
) -> None:
    if (
        not peer_ids
        or not source.get_schema().is_profile_schema
        or relationship_name not in PROFILE_PEER_RELATIONSHIP_NAMES
    ):
        return
    workflow = graphql_context.active_service.workflow
    context = graphql_context.to_event_context()
    # The change is committed, so a client error would invite a retry that adds or removes no peer.
    with log_exception_guard(log, f"Failed to submit the profile refresh of the peers of {source.get_id()}"):
        await submit_profile_refresh(
            workflow=workflow,
            branch_name=graphql_context.branch.name,
            node_ids=sorted(peer_ids),
            context=context,
            profile_id=source.get_id(),
        )


async def _update_source_profile_values(
    db: InfrahubDatabase,
    branch: Branch,
    source: Node,
    relationship_name: str,
    rel_schema: RelationshipSchema,
    relationship_modified: bool,
    profile_sourced_peers: list[RelationshipPeerData],
    profile_ids: set[str],
    user_id: str,
    node_changelog: NodeChangelog,
) -> NodeChangelog | None:
    """Keep the profile values of ``source`` in line with a change to one of its relationships.

    A change to the profiles of ``source`` applies them again, and a change to a relationship that a profile set
    makes it user-defined. The peers of a profile do not change here: the profile refresh flows update them.
    When the relationship is the profiles of ``source``, return the changes that the profiles made to it.
    """
    if relationship_name == "profiles":
        return await _apply_profiles(
            node=source, db=db, branch=branch, user_id=user_id, profiles_changed=relationship_modified
        )
    if relationship_modified and rel_schema.support_profiles:
        await _detach_relationship_from_profiles(
            db=db,
            branch=branch,
            source=source,
            rel_schema=rel_schema,
            profile_sourced_peers=profile_sourced_peers,
            profile_ids=profile_ids,
            user_id=user_id,
            node_changelog=node_changelog,
        )
    return None

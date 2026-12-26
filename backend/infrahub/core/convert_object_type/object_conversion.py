from __future__ import annotations

from typing import TYPE_CHECKING, Any, assert_never

from infrahub.core.attribute import BaseAttribute
from infrahub.core.branch import Branch
from infrahub.core.branch.enums import BranchStatus
from infrahub.core.constants import SYSTEM_USER_ID, BranchSupportType, RelationshipCardinality
from infrahub.core.manager import NodeManager
from infrahub.core.node.create import create_node
from infrahub.core.ownership.models import HolderKey, HolderVertex, StoredOwnerState
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.writer import OwnerStatesWrite
from infrahub.core.query.relationship import GetAllPeersIds
from infrahub.core.query.resource_manager import IPPoolChangeReserved, NumberPoolChangeReserved
from infrahub.core.rebase.state_store import RebaseBranchStateStore
from infrahub.core.registry import registry
from infrahub.core.relationship import RelationshipManager
from infrahub.core.schema import NodeSchema
from infrahub.core.timestamp import Timestamp
from infrahub.message_bus.messages.refresh_registry_branches import RefreshRegistryBranches
from infrahub.tasks.registry import update_branch_registry
from infrahub.workers.dependencies import get_message_bus

if TYPE_CHECKING:
    from infrahub_sdk.convert_object_type import ConversionFieldInput, ConversionFieldValue

    from infrahub.core.manager import BeforeDelete
    from infrahub.core.node import Node
    from infrahub.core.node.create import AfterSave
    from infrahub.database import InfrahubDatabase


def _get_conversion_field_raw_value(conv_field_value: ConversionFieldValue) -> Any:
    if conv_field_value.attribute_value is not None:
        return conv_field_value.attribute_value
    if conv_field_value.peer_id is not None:
        return conv_field_value.peer_id
    if conv_field_value.peers_ids is not None:
        return conv_field_value.peers_ids
    raise ValueError("ConversionFieldValue has not been validated correctly.")


async def get_out_rels_peers_ids(node: Node, db: InfrahubDatabase, at: Timestamp) -> list[str]:
    all_peers_ids: list[str] = []
    for name in node._relationships:
        relm: RelationshipManager = getattr(node, name)
        peers = await relm.get_db_peers(db=db, at=at)
        all_peers_ids.extend([str(peer.peer_id) for peer in peers])
    return all_peers_ids


async def build_data_new_node(db: InfrahubDatabase, mapping: dict[str, ConversionFieldInput], node: Node) -> dict:
    """Value of a given field on the target kind to convert is either an input source attribute/relationship of the source node, or a raw value.

    Raises:
        ValueError: When a `ConversionFieldInput` entry has not been validated correctly.

    """
    data = {}
    for dest_field_name, conv_field_input in mapping.items():
        if conv_field_input.source_field is not None:
            # Fetch the value of the corresponding field from the node being converted.
            item = getattr(node, conv_field_input.source_field)
            if isinstance(item, BaseAttribute):
                data[dest_field_name] = item.value
            elif isinstance(item, RelationshipManager):
                if item.schema.cardinality == RelationshipCardinality.ONE:
                    peer = await item.get_peer(db=db)
                    if peer is not None:
                        data[dest_field_name] = {"id": peer.id}
                    # else, relationship is optional, and if the target relationship is mandatory an error will be raised during creation
                elif item.schema.cardinality == RelationshipCardinality.MANY:
                    data[dest_field_name] = [{"id": peer.id} for peer in (await item.get_peers(db=db)).values()]
                else:
                    assert_never(item.schema.cardinality)
        elif conv_field_input.data is not None:
            data[dest_field_name] = _get_conversion_field_raw_value(conv_field_input.data)
        elif conv_field_input.use_default_value is True:
            pass  # default value will be used automatically when creating the node
        else:
            raise ValueError("ConversionFieldInput has not been validated correctly.")
    return data


async def get_unidirectional_rels_peers_ids(
    node: Node, branch: Branch, db: InfrahubDatabase, at: Timestamp
) -> list[str]:
    """Returns peers ids of nodes connected to input `node` through an incoming unidirectional relationship."""
    out_rels_identifier = [rel.identifier for rel in node.get_schema().relationships]
    branch_agnostic = node.get_schema().branch == BranchSupportType.AGNOSTIC
    query = await GetAllPeersIds.init(
        db=db,
        node_id=node.id,
        branch=branch,
        exclude_identifiers=out_rels_identifier,
        branch_agnostic=branch_agnostic,
        at=at,
    )
    await query.execute(db=db)
    return query.get_peers_uuids()


def _has_pass_thru_aware_attributes(node_schema: NodeSchema, mapping: dict[str, ConversionFieldInput]) -> bool:
    aware_attributes = [attr for attr in node_schema.attributes if attr.branch != BranchSupportType.AGNOSTIC]
    aware_attributes_pass_thru = [
        attr.name for attr in aware_attributes if attr.name in mapping and mapping[attr.name].source_field is not None
    ]
    return len(aware_attributes_pass_thru) > 0


async def validate_conversion(
    deleted_node: Node, branch: Branch, db: InfrahubDatabase, timestamp_before_conversion: Timestamp
) -> None:
    deleted_node_out_rels_peer_ids = await get_out_rels_peers_ids(
        node=deleted_node, db=db, at=timestamp_before_conversion
    )
    deleted_node_unidir_rels_peer_ids = await get_unidirectional_rels_peers_ids(
        node=deleted_node, db=db, branch=branch, at=timestamp_before_conversion
    )

    # Make sure relationships with constraints are not broken by retrieving them
    peers_ids = deleted_node_out_rels_peer_ids + deleted_node_unidir_rels_peer_ids
    peers = await NodeManager.get_many(ids=peers_ids, db=db, prefetch_relationships=True, branch=branch)
    for peer in peers.values():
        peer.validate_relationships()


async def convert_and_validate_object_type(
    node: Node,
    target_schema: NodeSchema,
    mapping: dict[str, ConversionFieldInput],
    branch: Branch,
    db: InfrahubDatabase,
    user_id: str = SYSTEM_USER_ID,
    before_delete: BeforeDelete | None = None,
    change_check: AfterSave | None = None,
) -> Node:
    """Convert the node in one transaction, and check the relationships of its peers.

    `before_delete` runs with the node before it is deleted, and `change_check` runs after the new node and its owner
    states are saved, both in that transaction.
    """
    async with db.start_transaction() as dbt:
        timestamp_before_conversion = Timestamp()
        new_node = await convert_object_type(
            node=node,
            target_schema=target_schema,
            mapping=mapping,
            branch=branch,
            db=dbt,
            user_id=user_id,
            before_delete=before_delete,
            change_check=change_check,
        )
        await validate_conversion(
            deleted_node=node, branch=branch, db=dbt, timestamp_before_conversion=timestamp_before_conversion
        )

    # Refresh outside the transaction otherwise other workers would pull outdated branch objects.
    message_bus = await get_message_bus()
    await message_bus.send(RefreshRegistryBranches())

    return new_node


async def _converted_owner_states(
    db: InfrahubDatabase,
    branch: Branch,
    node: Node,
    target_schema: NodeSchema,
    mapping: dict[str, ConversionFieldInput],
) -> dict[HolderKey, StoredOwnerState]:
    """Return the owner state of each holder of the new node, from the owner states of the node it replaces."""
    stored = await OwnershipRepository(db=db, branch=branch, at=None).read(node_ids=[node.id], attributes=True)
    # The new node holds the copied owners as its own, as a delete of the template leaves them.
    holders = {
        holder: StoredOwnerState(owner_ids=state.owner_ids)
        for holder, state in (stored[node.id].holders.items() if node.id in stored else ())
    }
    # An attribute or a relationship of the new kind takes the owners and the sources of the one its value comes from.
    owner_states = {
        holder: state
        for holder, state in holders.items()
        if holder.vertex in {HolderVertex.NODE, HolderVertex.TARGET_SET}
    }
    for field_name, field_input in mapping.items():
        if field_input.source_field is None:
            continue
        source_holder = HolderKey.for_field(schema=node.get_schema(), field_name=field_input.source_field)
        target_holder = HolderKey.for_field(schema=target_schema, field_name=field_name)
        if source_holder is None or target_holder is None:
            continue
        # A relationship can hold sources without owners, so each kind of holder is copied on its own.
        sources_holders = (
            source_holder.sources(),
            target_holder.sources(),
        )
        for source_key, target_key in ((source_holder, target_holder), sources_holders):
            if source_key in holders:
                owner_states[target_key] = holders[source_key]
    return owner_states


async def convert_object_type(
    node: Node,
    target_schema: NodeSchema,
    mapping: dict[str, ConversionFieldInput],
    branch: Branch,
    db: InfrahubDatabase,
    user_id: str = SYSTEM_USER_ID,
    before_delete: BeforeDelete | None = None,
    change_check: AfterSave | None = None,
) -> Node:
    """Delete the node and return the new created one. If creation fails, the node is not deleted, and raise an error.

    An extra check is performed on input node peers relationships to make sure they are still valid.
    The new node takes the owner states of the node. `user_id` is the user of the write of these states.
    `before_delete` runs with the node before it is deleted, and `change_check` runs after the new node and its owner
    states are saved.

    Raises:
        ValueError: When the node schema is not a `NodeSchema`, when deletion does not return exactly one node,
            or when converting an agnostic node with aware attributes on a non-default branch.

    """
    node_schema = node.get_schema()
    if not isinstance(node_schema, NodeSchema):
        raise ValueError(f"Only a node with a NodeSchema can be converted, got {type(node_schema)}")

    conversion_timestamp = Timestamp()
    # The delete closes the owner edges of the node, so the read comes first.
    owner_states = await _converted_owner_states(
        db=db, branch=branch, node=node, target_schema=target_schema, mapping=mapping
    )

    # Delete the node, so we delete relationships with peers as well, which might temporarily break cardinality constraints
    # but they should be restored when creating the new node.
    deleted_nodes = await NodeManager.delete(
        db=db, branch=branch, nodes=[node], cascade_delete=False, before_delete=before_delete
    )
    if len(deleted_nodes) != 1:
        raise ValueError(f"Deleted {len(deleted_nodes)} nodes instead of 1")

    data_new_node = await build_data_new_node(db, mapping, node)

    if node_schema.branch == BranchSupportType.AGNOSTIC and _has_pass_thru_aware_attributes(
        node_schema=node_schema, mapping=mapping
    ):
        if not branch.is_default:
            raise ValueError(
                f"Conversion of {node_schema.kind} is not allowed on branch {branch.name} because it is agnostic and has aware attributes"
            )

        # When converting an agnostic node with aware attributes, we need to put other branches in NEED_REBASE state
        # as aware attributes do not exist in other branches after conversion
        active_user_branches = await Branch.get_list(
            db=db, exclude_global=True, exclude_default=True, exclude_terminal=True
        )
        state_store = RebaseBranchStateStore(db=db, branch_registry=registry)
        for br in active_user_branches:
            await state_store.set_status_outside_rebase(branch=br, status=BranchStatus.NEED_REBASE)
            # Registry of other API workers are updated outside the transaction
            await update_branch_registry(db=db, branch=br)

    node_created = await create_node(
        data=data_new_node,
        db=db,
        branch=branch,
        schema=target_schema,
        owner_write=OwnerStatesWrite(owner_states=owner_states, user_id=user_id, copied=True),
        change_check=change_check,
    )

    # The converted node gets a new id, so its pool reservations must move to that id.
    query = await IPPoolChangeReserved.init(
        db=db,
        existing_identifier=node.get_id(),
        new_identifier=node_created.get_id(),
        branch=branch,
    )
    await query.execute(db=db)

    number_pool_query = await NumberPoolChangeReserved.init(
        db=db,
        existing_node_id=node.get_id(),
        new_node_id=node_created.get_id(),
        existing_identifier=node.get_id(),
        new_identifier=node_created.get_id(),
        not_closed_before=conversion_timestamp,
        branch=branch,
    )
    await number_pool_query.execute(db=db)

    return node_created

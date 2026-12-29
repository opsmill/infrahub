from __future__ import annotations

import hashlib
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import RelationshipCardinality
from infrahub.core.schema import GenericSchema
from infrahub.pools.attribute_pool_applier_factory import build_attribute_pool_applier
from infrahub.pools.number_pool_locker import RESOURCE_POOL_LOCK_NAMESPACE, picking_lock_name
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.node_applier import NodeProfilesApplier

if TYPE_CHECKING:
    from collections.abc import Collection

    from infrahub.core.node import Node
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase


NUMBER_POOL_TARGET_LOCK_NAMESPACE = "number_pool_target"
RELATIONSHIP_COUNT_LOCK_NAMESPACE = "relationship_count"
OBJECT_UPDATE_LOCK_NAMESPACE = "object_update"


async def apply_payload_for_lock_names(db: InfrahubDatabase, node: Node, data: dict[str, Any]) -> None:
    """Apply a mutation payload to a node used only to compute lock names.

    The peers the payload replaces are left unread: the relationship lock names are built from the
    peers the payload sets, and no pool is allocated. Marking those relationships as fetched is what
    keeps `from_graphql` from reading them; this node is a preview that is never saved, so the peers
    it ends up holding only have to cover the payload. The relationships not set by the payload stay
    unmarked, so that they will be read if necessary instead of assumed empty.
    """
    node.mark_relationships_as_fetched(names=set(data))

    pool_applier = build_attribute_pool_applier(
        profiles_applier=NodeProfilesApplier(
            db=db, branch=node.get_branch(), profile_data_reader=ProfileDataReader(db=db, branch=node.get_branch())
        ),
        db=db,
        schema_branch=db.schema.get_schema_branch(name=node.get_branch().name),
    )
    await node.from_graphql(db=db, data=data, pool_applier=pool_applier, process_pools=False)


def _get_kinds_to_lock_on_object_mutation(kind: str, schema_branch: SchemaBranch) -> list[str]:
    """Return kinds for which we want to lock during creating / updating an object of a given schema node.

    Lock should be performed on schema kind and its generics having a uniqueness_constraint defined.
    If a generic uniqueness constraint is the same as the node schema one,
    it means node schema overrided this constraint, in which case we only need to lock on the generic.
    """
    node_schema = schema_branch.get(name=kind, duplicate=False)

    schema_uc = None
    kinds = []
    if node_schema.uniqueness_constraints:
        kinds.append(node_schema.kind)
        schema_uc = node_schema.uniqueness_constraints

    if isinstance(node_schema, GenericSchema):
        return kinds

    generics_kinds = node_schema.inherit_from

    node_schema_kind_removed = False
    for generic_kind in generics_kinds:
        generic_uc = schema_branch.get(name=generic_kind, duplicate=False).uniqueness_constraints
        if generic_uc:
            kinds.append(generic_kind)
            if not node_schema_kind_removed and generic_uc == schema_uc:
                # Check whether we should remove original schema kind as it simply overrides uniqueness_constraint
                # of a generic
                kinds.pop(0)
                node_schema_kind_removed = True
    return kinds


def _hash(value: str) -> str:
    # Do not use builtin `hash` for lock names as due to randomization results would differ between
    # different processes.
    return hashlib.sha256(value.encode()).hexdigest()


def _any_subtype_has_count_constraint(
    schema_branch: SchemaBranch, generic_schema: GenericSchema, identifier: str
) -> bool:
    """Return True if any concrete subtype of ``generic_schema`` declares ``identifier`` with a count constraint.

    A count constraint is cardinality=one, max_count, or min_count.
    """
    return any(
        rel.cardinality == RelationshipCardinality.ONE or rel.max_count or rel.min_count
        for subtype_kind in generic_schema.used_by
        for rel in schema_branch.get(name=subtype_kind, duplicate=False).get_relationships_by_identifier(id=identifier)
    )


def _attribute_pool_lock_name(from_pool: dict[str, Any]) -> str:
    """Return the lock that allocations take to pick a number from the pool, per division when the pool has a scope."""
    return picking_lock_name(pool_id=from_pool["id"], division_key=from_pool.get("division"))


def get_pool_lock_names(node: Node) -> set[str]:
    """Return the locks the node takes to draw from the resource pools its attributes and relationships name."""
    lock_names: set[str] = set()
    for attr_name in node.get_schema().attribute_names:
        attribute = getattr(node, attr_name, None)
        if attribute is not None and getattr(attribute, "from_pool", None) and "id" in attribute.from_pool:
            lock_names.add(_attribute_pool_lock_name(from_pool=attribute.from_pool))

    for rel_name in node._relationships:
        for rel in node.get_relationship(rel_name)._relationships:
            if rel.from_pool and "id" in rel.from_pool:
                lock_names.add(ip_pool_lock_name(pool_id=rel.from_pool["id"]))
    return lock_names


def ip_pool_lock_name(pool_id: str) -> str:
    """Return the name of the lock that allocations from the same IP address or IP prefix pool take."""
    return f"{RESOURCE_POOL_LOCK_NAMESPACE}.{pool_id}"


def get_lock_names_on_object_mutation(node: Node, schema_branch: SchemaBranch) -> list[str]:
    """Return lock names for object on which we want to avoid concurrent mutation (create/update).

    Lock names include kind, some generic kinds, resource pool ids, peer ids for cardinality one relationships,
    and values of attributes of corresponding uniqueness constraints.
    """
    return sorted(
        get_pool_lock_names(node=node)
        | _get_relationship_count_lock_names(node=node, schema_branch=schema_branch)
        | _get_uniqueness_lock_names(node=node, schema_branch=schema_branch)
    )


def get_lock_names_on_object_update(node: Node, schema_branch: SchemaBranch, field_names: Collection[str]) -> list[str]:
    """Return the lock names for an update that sets `field_names` on a stored node.

    An update that changes no element of a uniqueness constraint cannot make two nodes equal, so it does not wait for
    the mutations of other nodes with the same values. Two updates of the same node always exclude each other.
    """
    lock_names = get_pool_lock_names(node=node) | _get_relationship_count_lock_names(
        node=node, schema_branch=schema_branch
    )
    constrained_schemas = _get_schemas_with_uniqueness_lock(kind=node.get_kind(), schema_branch=schema_branch)
    if constrained_schemas:
        lock_names.add(f"{OBJECT_UPDATE_LOCK_NAMESPACE}.{node.id}")
    constraints = [constraint for schema in constrained_schemas for constraint in schema.uniqueness_constraints or []]
    if _may_change_uniqueness_values(schema=node.get_schema(), constraints=constraints, field_names=field_names):
        lock_names |= _get_uniqueness_lock_names(node=node, schema_branch=schema_branch)
    return sorted(lock_names)


def _get_schemas_with_uniqueness_lock(kind: str, schema_branch: SchemaBranch) -> list[MainSchemaTypes]:
    return [
        schema_branch.get(name=locked_kind, duplicate=False)
        for locked_kind in _get_kinds_to_lock_on_object_mutation(kind=kind, schema_branch=schema_branch)
    ]


def _may_change_uniqueness_values(
    schema: MainSchemaTypes, constraints: list[list[str]], field_names: Collection[str]
) -> bool:
    """Whether an update that sets `field_names` on a node of `schema` can change an element of `constraints`."""
    for path in {path for constraint in constraints for path in constraint}:
        field_name = path.split("__", maxsplit=1)[0]
        if field_name in field_names:
            return True
        if field_name in schema.relationship_names:
            continue
        attribute = schema.get_attribute_or_none(name=field_name)
        # A profile can set an optional attribute, and a computed one follows other attributes.
        if attribute is None or attribute.optional or attribute.computed_attribute:
            return True
    return False


def _get_relationship_count_lock_names(node: Node, schema_branch: SchemaBranch) -> set[str]:
    lock_names: set[str] = set()
    for rel_name in node._relationships:
        rel_manager = node.get_relationship(rel_name)
        for rel in rel_manager._relationships:
            peer_id = rel.peer_id
            if not peer_id or not rel.schema.identifier:
                continue

            # Check if this node's relationship has cardinality one or max/min_count constraint
            # This prevents concurrent updates to the same node's constrained relationship
            if rel.schema.cardinality == RelationshipCardinality.ONE or rel.schema.max_count or rel.schema.min_count:
                lock_names.add(f"{RELATIONSHIP_COUNT_LOCK_NAMESPACE}.{rel.schema.identifier}.{node.id}")

            # Check if the peer has count constraints on the reverse relationship
            # This includes cardinality one, max_count, and min_count constraints
            peer_schema = schema_branch.get(name=rel.schema.peer, duplicate=False)
            peer_rel = peer_schema.get_relationship_by_identifier(id=rel.schema.identifier, raise_on_error=False)
            if peer_rel and (
                peer_rel.cardinality == RelationshipCardinality.ONE or peer_rel.max_count or peer_rel.min_count
            ):
                lock_names.add(f"{RELATIONSHIP_COUNT_LOCK_NAMESPACE}.{rel.schema.identifier}.{peer_id}")
            elif (
                peer_rel is None
                and isinstance(peer_schema, GenericSchema)
                and _any_subtype_has_count_constraint(
                    schema_branch=schema_branch, generic_schema=peer_schema, identifier=rel.schema.identifier
                )
            ):
                # The relationship is declared on a concrete subtype rather than on the
                # generic peer. Acquire the lock conservatively if any subtype carries
                # a count constraint for this identifier: this never under-locks; it
                # may over-lock when the actual peer's concrete kind has no constraint.
                lock_names.add(f"{RELATIONSHIP_COUNT_LOCK_NAMESPACE}.{rel.schema.identifier}.{peer_id}")

    return lock_names


def _get_uniqueness_lock_names(node: Node, schema_branch: SchemaBranch) -> set[str]:
    lock_names: set[str] = set()
    for schema in _get_schemas_with_uniqueness_lock(kind=node.get_kind(), schema_branch=schema_branch):
        ucs = schema.uniqueness_constraints
        if ucs is None:
            continue

        ucs_lock_names: list[str] = []
        uc_attributes_names = set()

        for uc in ucs:
            uc_attributes_values = []
            # Keep only attributes constraints
            for field_path in uc:
                # Some attributes may exist in different uniqueness constraints, we de-duplicate them
                if field_path in uc_attributes_names:
                    continue

                # Exclude relationships uniqueness constraints
                schema_path = schema.parse_schema_path(path=field_path, schema=schema_branch)
                if schema_path.related_schema is not None or schema_path.attribute_schema is None:
                    continue

                uc_attributes_names.add(field_path)
                attr = getattr(node, schema_path.attribute_schema.name, None)
                if attr is None or attr.value is None:
                    # `attr.value` being None corresponds to optional unique attribute.
                    # `attr` being None is not supposed to happen.
                    value_hashed = _hash("")
                else:
                    value_hashed = _hash(str(attr.value))

                uc_attributes_values.append(value_hashed)

            if uc_attributes_values:
                uc_lock_name = ".".join(uc_attributes_values)
                ucs_lock_names.append(uc_lock_name)

        if not ucs_lock_names:
            continue

        partial_lock_name = schema.kind + "." + ".".join(ucs_lock_names)
        lock_names.add(build_object_lock_name(partial_lock_name))

    return lock_names


def build_object_lock_name(name: str) -> str:
    return f"global.object.{name}"

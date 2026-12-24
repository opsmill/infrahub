"""Resolvers for the owner fields and the permission report of node metadata."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Any

from aiodataloader import DataLoader
from graphql import GraphQLObjectType, get_argument_values, get_named_type
from graphql.execution.collect_fields import collect_sub_fields

from infrahub.core.manager import NodeManager
from infrahub.core.ownership.models import (
    NODE_SOURCES_HOLDER,
    HolderKey,
    OwnerReference,
    ResolvedOwnership,
    StoredNodeOwnership,
)
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.ownership.resolution import resolve_target_ownership
from infrahub.core.ownership.resolver import OwnershipResolver
from infrahub.database import retry_db_transaction
from infrahub.exceptions import ValidationError
from infrahub.workers.dependencies import get_change_check

if TYPE_CHECKING:
    from graphql import GraphQLResolveInfo

    from infrahub.core.branch import Branch
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase
    from infrahub.graphql.initialization import GraphqlContext
    from infrahub.permissions.change_check.interface import ChangeCheck
    from infrahub.permissions.change_check.models import ItemPermissions
    from infrahub.permissions.manager import PermissionManager


MetadataNodeValue = str | tuple[str, ...] | bool | None


class NodeOwnershipLoader(DataLoader[str, ResolvedOwnership | None]):
    """Load the owners that apply to the nodes that the fields of one request ask for, with one batch."""

    def __init__(self, db: InfrahubDatabase, branch: Branch, at: Timestamp | None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.db = db
        self.branch = branch
        self.at = at

    async def batch_load_fn(self, keys: list[str]) -> list[ResolvedOwnership | None]:
        async with self.db.start_session(read_only=True) as db:
            repository = OwnershipRepository(db=db, branch=self.branch, at=self.at)
            resolved = await OwnershipResolver(repository=repository).resolve(node_ids=keys)
        return [resolved.get(key) for key in keys]


class FieldOwnershipLoader(DataLoader[tuple[str, HolderKey], ResolvedOwnership | None]):
    """Load the owners that apply to the fields that one request asks for, with one batch for all nodes and fields.

    A key is the ID of a node with the holder of the owners of one of its fields.
    """

    def __init__(self, db: InfrahubDatabase, branch: Branch, at: Timestamp | None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.db = db
        self.branch = branch
        self.at = at

    async def batch_load_fn(self, keys: list[tuple[str, HolderKey]]) -> list[ResolvedOwnership | None]:
        async with self.db.start_session(read_only=True) as db:
            repository = OwnershipRepository(db=db, branch=self.branch, at=self.at)
            resolved = await OwnershipResolver(repository=repository).resolve_holders(holders=keys)
        return [resolved.get(key) for key in keys]


class StoredOwnershipLoader(DataLoader[str, StoredNodeOwnership | None]):
    """Load the owner states that the nodes of one request store, with one batch."""

    def __init__(
        self, db: InfrahubDatabase, branch: Branch, at: Timestamp | None, attributes: bool, **kwargs: Any
    ) -> None:
        """Give `attributes` True to load the owner states and the sources of the attributes of each node also."""
        super().__init__(**kwargs)
        self.db = db
        self.branch = branch
        self.at = at
        self.attributes = attributes

    async def batch_load_fn(self, keys: list[str]) -> list[StoredNodeOwnership | None]:
        async with self.db.start_session(read_only=True) as db:
            stored = await OwnershipRepository(db=db, branch=self.branch, at=self.at).read(
                node_ids=keys, attributes=self.attributes
            )
        return [stored.get(key) for key in keys]


class MetadataNodeLoader(DataLoader[str, OwnerReference]):
    """Load the kind and the labels of the nodes that metadata refers to, whatever the permissions of the user."""

    def __init__(self, db: InfrahubDatabase, branch: Branch, at: Timestamp | None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.db = db
        self.branch = branch
        self.at = at

    async def batch_load_fn(self, keys: list[str]) -> list[OwnerReference]:
        references: list[OwnerReference] = []
        async with self.db.start_session(read_only=True) as db:
            nodes = await NodeManager.get_many(db=db, ids=list(keys), branch=self.branch, at=self.at)
            for key in keys:
                node = nodes.get(key)
                if node is None:
                    references.append(OwnerReference(id=key, kind=None, display_label=None, hfid=None, is_deleted=True))
                    continue
                hfid = await node.get_hfid(db=db)
                references.append(
                    OwnerReference(
                        id=key,
                        kind=node.get_kind(),
                        display_label=await node.get_display_label(db=db),
                        hfid=tuple(hfid) if hfid is not None else None,
                        is_deleted=False,
                    )
                )
        return references


class NodePermissionsLoader(DataLoader[tuple[str, str], "ItemPermissions"]):
    """Load what the user of one request can do to the nodes of a page, with one report for the page.

    A key is the ID and the kind of a node. All nodes of the page get the report of the same fields.
    """

    def __init__(
        self,
        db: InfrahubDatabase,
        branch: Branch,
        permissions: PermissionManager,
        change_check: ChangeCheck,
        fields: list[str] | None,
        **kwargs: Any,
    ) -> None:
        """Give in `fields` the attributes and relationships to report, or None for every one of each kind."""
        super().__init__(**kwargs)
        self.db = db
        self.branch = branch
        self.permissions = permissions
        self.change_check = change_check
        self.fields = fields

    async def batch_load_fn(self, keys: list[tuple[str, str]]) -> list[ItemPermissions]:
        async with self.db.start_session(read_only=True) as db:
            reports = await self.change_check.report(
                db=db, branch=self.branch, permissions=self.permissions, nodes=dict(keys), fields=self.fields
            )
        reports_by_node = {report.node_id: report for report in reports}
        if not self.fields:
            return [reports_by_node[node_id] for node_id, _ in keys]
        names_by_kind = {kind: self._reported_names(kind=kind) for kind in {kind for _, kind in keys}}
        return [
            replace(report, fields={name: report.fields[name] for name in names_by_kind[kind]})
            for report, kind in ((reports_by_node[node_id], kind) for node_id, kind in keys)
        ]

    def _reported_names(self, kind: str) -> list[str]:
        """Return the asked fields that the kind has, in the order of its schema."""
        schema = self.db.schema.get(name=kind, branch=self.branch, duplicate=False)
        asked = set(self.fields or ())
        return [name for name in (*schema.attribute_names, *schema.relationship_names) if name in asked]


def _to_graphql(resolved: ResolvedOwnership) -> dict[str, Any]:
    return {
        "state": resolved.state,
        "origin": resolved.origin,
        "origin_node": {"id": resolved.origin_node_id} if resolved.origin_node_id else None,
        "owners": [{"id": owner_id} for owner_id in resolved.owner_ids],
    }


class OwnershipGraphqlResolver:
    """Resolve the owner fields of one request with one batch for the owners and one for the nodes they refer to."""

    def __init__(self) -> None:
        self._node_loaders: dict[tuple[str, str], NodeOwnershipLoader] = {}
        self._field_loaders: dict[tuple[str, str], FieldOwnershipLoader] = {}
        self._stored_loaders: dict[tuple[str, str, bool], StoredOwnershipLoader] = {}
        self._metadata_node_loaders: dict[tuple[str, str], MetadataNodeLoader] = {}
        self._permission_loaders: dict[tuple[str, str, frozenset[str] | None], NodePermissionsLoader] = {}

    @staticmethod
    def _loader_key(context: GraphqlContext) -> tuple[str, str]:
        return context.branch.name, context.at.to_string() if context.at else ""

    def _node_loader(self, context: GraphqlContext) -> NodeOwnershipLoader:
        key = self._loader_key(context=context)
        if key not in self._node_loaders:
            self._node_loaders[key] = NodeOwnershipLoader(db=context.db, branch=context.branch, at=context.at)
        return self._node_loaders[key]

    def _field_loader(self, context: GraphqlContext) -> FieldOwnershipLoader:
        key = self._loader_key(context=context)
        if key not in self._field_loaders:
            self._field_loaders[key] = FieldOwnershipLoader(db=context.db, branch=context.branch, at=context.at)
        return self._field_loaders[key]

    def _stored_loader(self, context: GraphqlContext, attributes: bool = False) -> StoredOwnershipLoader:
        key = (*self._loader_key(context=context), attributes)
        if key not in self._stored_loaders:
            self._stored_loaders[key] = StoredOwnershipLoader(
                db=context.db, branch=context.branch, at=context.at, attributes=attributes
            )
        return self._stored_loaders[key]

    def _metadata_node_loader(self, context: GraphqlContext, branch: Branch | None = None) -> MetadataNodeLoader:
        branch = branch or context.branch
        key = (branch.name, context.at.to_string() if context.at else "")
        if key not in self._metadata_node_loaders:
            self._metadata_node_loaders[key] = MetadataNodeLoader(db=context.db, branch=branch, at=context.at)
        return self._metadata_node_loaders[key]

    def field_reference(
        self, context: GraphqlContext, schema: MainSchemaTypes, node_id: str, field_name: str, load: bool
    ) -> dict[str, Any] | None:
        """Return the reference that the `ownership` of one field of a node resolves from, and None for another field.

        With `load`, the read of the owners starts now, so that the fields of all parent nodes share one batch also
        when the caller awaits a read for each parent before the `ownership` resolver runs.
        """
        holder = HolderKey.for_field(schema=schema, field_name=field_name)
        if holder is None:
            return None
        if load:
            self._field_loader(context=context).load((node_id, holder))
        return {"node_id": node_id, "holder": holder}

    def field_sources_reference(
        self, context: GraphqlContext, schema: MainSchemaTypes, node_id: str, field_name: str, load: bool
    ) -> dict[str, Any] | None:
        """Return the reference that the `sources` of one relationship of a node resolves from, and None for another field.

        With `load`, the read of the sources starts now, for the same reason as the read of the owners of a field.
        """
        holder = HolderKey.for_field(schema=schema, field_name=field_name)
        if holder is None:
            return None
        if load:
            self._stored_loader(context=context).load(node_id)
        return {"node_id": node_id, "holder": holder.sources()}

    async def resolve_ownership(self, parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
        """Resolve the owners of a node or of one of its fields from the reference that the parent holds.

        The reference is `{"node_id": ...}` for a node, with `"holder"` for one field of the node.
        """
        reference = parent.get(info.field_name)
        if not reference:
            return None
        resolved: ResolvedOwnership | None
        if "holder" in reference:
            resolved = await self._field_loader(context=info.context).load((reference["node_id"], reference["holder"]))
        else:
            resolved = await self._node_loader(context=info.context).load(reference["node_id"])
        return _to_graphql(resolved=resolved) if resolved else None

    async def resolve_sources(self, parent: dict[str, Any], info: GraphQLResolveInfo) -> list[dict[str, Any]]:
        """Resolve the sources of a node or of one of its fields from the reference that the parent holds.

        The reference is `{"node_id": ...}` for a node, with `"holder"` for one field of the node. The reference of an
        attribute also gives the `"tracking_pool_id"` of the number pool that tracks its value, which comes first.
        """
        reference = parent.get(info.field_name)
        if not reference:
            return []
        holder: HolderKey = reference.get("holder", NODE_SOURCES_HOLDER)
        stored = await self._stored_loader(context=info.context, attributes=holder.is_attribute).load(
            reference["node_id"]
        )
        source_ids = (stored.get(holder).owner_ids if stored else None) or ()
        if tracking_pool_id := reference.get("tracking_pool_id"):
            source_ids = (tracking_pool_id, *(source_id for source_id in source_ids if source_id != tracking_pool_id))
        return [{"id": source_id} for source_id in source_ids]

    async def resolve_target_ownership(self, parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
        """Resolve the owners that a profile or an object template gives to its nodes, from its reference."""
        reference = parent.get(info.field_name)
        if not reference:
            return None
        stored = await self._stored_loader(context=info.context).load(reference["node_id"])
        return _to_graphql(resolved=resolve_target_ownership(node=stored)) if stored else None

    async def resolve_target_field_ownership(
        self, parent: dict[str, Any], info: GraphQLResolveInfo, fields: list[str] | None
    ) -> list[dict[str, Any]] | None:
        """Resolve the owners that a profile or an object template gives to the fields of its nodes.

        Args:
            parent: The node metadata, with the `{"node_id": ..., "target_kind": ...}` reference under the field name.
            info: The GraphQL execution info.
            fields: The names of the fields to return. None gives all attributes and relationships of the nodes.

        Raises:
            ValidationError: When a name in `fields` is not an attribute or a relationship of the nodes.

        """
        reference = parent.get(info.field_name)
        if not reference:
            return None
        holders = _target_field_holders(info=info, target_kind=reference["target_kind"], fields=fields)
        stored = await self._stored_loader(context=info.context).load(reference["node_id"])
        if stored is None:
            return None
        return [
            {"field": name, "ownership": _to_graphql(resolved=resolve_target_ownership(node=stored, holder=holder))}
            for name, holder in holders
        ]

    async def resolve_target_field_sources(
        self, parent: dict[str, Any], info: GraphQLResolveInfo, fields: list[str] | None
    ) -> list[dict[str, Any]] | None:
        """Resolve the sources that a profile or an object template gives to the fields of its nodes.

        Args:
            parent: The node metadata, with the `{"node_id": ..., "target_kind": ...}` reference under the field name.
            info: The GraphQL execution info.
            fields: The names of the fields to return. None gives all attributes and relationships of the nodes.

        Raises:
            ValidationError: When a name in `fields` is not an attribute or a relationship of the nodes.

        """
        reference = parent.get(info.field_name)
        if not reference:
            return None
        holders = _target_field_holders(info=info, target_kind=reference["target_kind"], fields=fields)
        stored = await self._stored_loader(context=info.context).load(reference["node_id"])
        if stored is None:
            return None
        return [
            {
                "field": name,
                "sources": [{"id": source_id} for source_id in stored.get(holder.sources().given()).owner_ids or ()],
            }
            for name, holder in holders
        ]

    async def resolve_permissions(self, parent: dict[str, Any], info: GraphQLResolveInfo) -> ItemPermissions | None:
        """Resolve what the user can do to a node from the `{"node_id": ..., "kind": ...}` reference of the parent.

        The report holds only the attributes and the relationships that the query asks for.
        A request without an account session has no permissions, so it gets None.
        """
        reference = parent.get(info.field_name)
        context: GraphqlContext = info.context
        if not reference or context.permissions is None:
            return None
        fields = _asked_permission_fields(info=info)
        key = (*self._loader_key(context=context), None if fields is None else frozenset(fields))
        if key not in self._permission_loaders:
            self._permission_loaders[key] = NodePermissionsLoader(
                db=context.db,
                branch=context.branch,
                permissions=context.permissions,
                change_check=get_change_check(),
                fields=fields,
            )
        return await self._permission_loaders[key].load((reference["node_id"], reference["kind"]))

    async def load_metadata_nodes(
        self, context: GraphqlContext, node_ids: list[str], branch: Branch | None = None
    ) -> list[OwnerReference]:
        """Return the kind and the labels that each node has now on the branch, or mark it as deleted.

        Args:
            branch: The branch to read the nodes on. Defaults to the branch of the request.

        """
        return await self._metadata_node_loader(context=context, branch=branch).load_many(node_ids)

    async def resolve_metadata_node_field(self, parent: dict[str, Any], info: GraphQLResolveInfo) -> MetadataNodeValue:
        """Resolve one field of a node that metadata refers to.

        Raises:
            ValueError: When the field is not a field that the reference of the node holds.

        """
        reference = await self._metadata_node_loader(context=info.context).load(parent["id"])
        match info.field_name:
            case "kind":
                return reference.kind
            case "display_label":
                return reference.display_label
            case "hfid":
                return reference.hfid
            case "is_deleted":
                return reference.is_deleted
            case _:
                raise ValueError(f"A node that metadata refers to has no field {info.field_name}")


def _asked_permission_fields(info: GraphQLResolveInfo) -> list[str] | None:
    """Return the names in the `fields` selections under a permission report, each name one time.

    Returns:
        An empty list when the query does not select `fields`, and None when one selection asks for all fields.

    Raises:
        TypeError: When the field does not return an object type.

    """
    report_type = get_named_type(info.return_type)
    if not isinstance(report_type, GraphQLObjectType):
        raise TypeError(f"{info.field_name} does not return an object type")
    selected = collect_sub_fields(info.schema, info.fragments, info.variable_values, report_type, info.field_nodes)
    names: dict[str, None] = {}
    # A query can select `fields` several times, each time under another alias.
    for nodes in selected.values():
        if nodes[0].name.value != "fields":
            continue
        asked = get_argument_values(report_type.fields["fields"], nodes[0], info.variable_values).get("fields")
        if asked is None:
            return None
        names.update(dict.fromkeys(asked))
    return list(names)


def _target_field_holders(
    info: GraphQLResolveInfo, target_kind: str, fields: list[str] | None
) -> list[tuple[str, HolderKey]]:
    """Return each named field of the nodes of a profile or an object template, with its holder on the nodes.

    Raises:
        ValidationError: When a name in `fields` is not an attribute or a relationship of the nodes.

    """
    context: GraphqlContext = info.context
    schema = context.db.schema.get_schema_branch(name=context.branch.name).get(name=target_kind, duplicate=False)
    names = fields if fields is not None else [*schema.attribute_names, *schema.relationship_names]
    holders: list[tuple[str, HolderKey]] = []
    for name in names:
        holder = HolderKey.for_field(schema=schema, field_name=name)
        if holder is None:
            raise ValidationError(
                {f"{info.field_name}.fields": f"{name} is not an attribute or a relationship of {schema.kind}"}
            )
        holders.append((name, holder))
    return holders


@retry_db_transaction(name="ownership_resolver")
async def ownership_resolver(parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.ownership_resolver.resolve_ownership(parent=parent, info=info)


@retry_db_transaction(name="sources_resolver")
async def sources_resolver(parent: dict[str, Any], info: GraphQLResolveInfo) -> list[dict[str, Any]]:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.ownership_resolver.resolve_sources(parent=parent, info=info)


@retry_db_transaction(name="target_ownership_resolver")
async def target_ownership_resolver(parent: dict[str, Any], info: GraphQLResolveInfo) -> dict[str, Any] | None:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.ownership_resolver.resolve_target_ownership(parent=parent, info=info)


@retry_db_transaction(name="target_field_sources_resolver")
async def target_field_sources_resolver(
    parent: dict[str, Any], info: GraphQLResolveInfo, fields: list[str] | None = None
) -> list[dict[str, Any]] | None:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.ownership_resolver.resolve_target_field_sources(
        parent=parent, info=info, fields=fields
    )


@retry_db_transaction(name="target_field_ownership_resolver")
async def target_field_ownership_resolver(
    parent: dict[str, Any], info: GraphQLResolveInfo, fields: list[str] | None = None
) -> list[dict[str, Any]] | None:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.ownership_resolver.resolve_target_field_ownership(
        parent=parent, info=info, fields=fields
    )


@retry_db_transaction(name="metadata_node_resolver")
async def metadata_node_resolver(parent: dict[str, Any], info: GraphQLResolveInfo) -> MetadataNodeValue:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.ownership_resolver.resolve_metadata_node_field(parent=parent, info=info)


@retry_db_transaction(name="node_permissions_resolver")
async def node_permissions_resolver(parent: dict[str, Any], info: GraphQLResolveInfo) -> ItemPermissions | None:
    graphql_context: GraphqlContext = info.context
    return await graphql_context.ownership_resolver.resolve_permissions(parent=parent, info=info)


def field_permissions_resolver(
    parent: ItemPermissions,
    info: GraphQLResolveInfo,  # noqa: ARG001
    fields: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Filter the report of the node, so that the names in `fields` need no other report."""
    return [
        {"field": name, "update": decision}
        for name, decision in parent.fields.items()
        if fields is None or name in fields
    ]

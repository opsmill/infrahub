from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from infrahub.core.constants import (
    OBJECT_TEMPLATE_NAME_ATTR,
    OBJECT_TEMPLATE_RELATIONSHIP_NAME,
    RelationshipCardinality,
    RelationshipKind,
)
from infrahub.core.constants.schema import RESOURCE_POOL_REL_SUFFIX
from infrahub.pools.scope import AllocationScope

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreObjectTemplate
    from infrahub.core.schema import MainSchemaTypes
    from infrahub.database import InfrahubDatabase
    from infrahub.pools.allocator import PoolAllocator


TEMPLATE_GROUP_FOR_INSTANCES_REL_MAP: dict[str, str] = {
    "member_of_groups_for_instances": "member_of_groups",
    "subscriber_of_groups_for_instances": "subscriber_of_groups",
}

# A hard list: a relationship kind that is not named here is never read when a template is applied,
# so a kind newly added to a template has to be classified here.
# `test_relationship_kinds_on_templates_are_classified` fails while one is left unclassified.
TEMPLATE_APPLICATION_RELATIONSHIP_KINDS = frozenset(
    {
        RelationshipKind.ATTRIBUTE,
        RelationshipKind.COMPONENT,
        RelationshipKind.GENERIC,
        RelationshipKind.PARENT,
        RelationshipKind.PROFILE,
    }
)


def get_relationship_names_to_read(schema: MainSchemaTypes) -> set[str]:
    """Return the names of the relationships an object template is read for."""
    return {rel.name for rel in schema.relationships if rel.kind in TEMPLATE_APPLICATION_RELATIONSHIP_KINDS}


def gives_only_properties(value: Any) -> bool:
    """Whether the input of an attribute gives properties, such as owners, but no value, no pool and no reset."""
    return isinstance(value, dict) and not {"value", "from_pool", "is_default"} & value.keys()


@dataclass(frozen=True)
class TemplatePoolFields:
    """The fields an object template hands over to a resource pool."""

    pending: set[str] = field(default_factory=set)
    """Names of the fields whose allocation was deferred."""

    allocated: dict[str, str] = field(default_factory=dict)
    """Attribute name mapped to the id of the pool its value was drawn from."""


@dataclass(frozen=True)
class AppliedTemplate:
    """Everything applying an object template produced."""

    fields: dict[str, Any]
    """The template's fields merged over the caller's, the caller's winning."""

    pools: TemplatePoolFields
    """What the template asked of resource pools while producing those fields."""


class NodeTemplateApplier:
    """Applies a template to produce field data for a new node."""

    def __init__(self, db: InfrahubDatabase, branch: Branch, pool_allocator: PoolAllocator) -> None:
        self.db = db
        self.branch = branch
        self.pool_allocator = pool_allocator
        self._pool_pending_fields: set[str] = set()
        self._allocated_attribute_pools: dict[str, str] = {}

    async def apply(
        self,
        template: CoreObjectTemplate,
        target_schema: MainSchemaTypes,
        target_id: str,
        user_fields: dict[str, Any],
    ) -> AppliedTemplate:
        """Apply the template and return what it produced. The caller's fields take precedence.

        What the pools were asked for is reset here, so applying a template reports its own
        allocations rather than those of anything applied before it.
        """
        self._pool_pending_fields = set()
        self._allocated_attribute_pools = {}
        fields = dict(user_fields)
        await self._apply_attributes(template=template, fields=fields)
        await self._apply_relationships(
            template=template, target_schema=target_schema, target_id=target_id, fields=fields
        )
        return AppliedTemplate(
            fields=fields,
            pools=TemplatePoolFields(pending=self._pool_pending_fields, allocated=self._allocated_attribute_pools),
        )

    async def _apply_attributes(self, template: CoreObjectTemplate, fields: dict[str, Any]) -> None:
        for attr_name in template.get_schema().attribute_names:
            given = fields.get(attr_name)
            if attr_name == OBJECT_TEMPLATE_NAME_ATTR or (
                attr_name in fields and not gives_only_properties(value=given)
            ):
                continue

            attr = template.get_attribute(name=attr_name)
            if attr.value is None:
                continue

            field_data: dict[str, Any] = {"value": attr.value, "source": attr.source_id or template.id}
            if attr.is_from_profile:
                field_data["is_from_profile"] = True
            fields[attr_name] = {**field_data, **(given or {})}

    async def _apply_relationships(
        self, template: CoreObjectTemplate, target_schema: MainSchemaTypes, target_id: str, fields: dict[str, Any]
    ) -> None:
        template_schema = template.get_schema()
        for rel_name in template_schema.relationship_names:
            rel_schema = template_schema.get_relationship(name=rel_name)

            if rel_name.endswith(RESOURCE_POOL_REL_SUFFIX):
                await self._handle_pool_relationship(
                    template=template,
                    pool_rel_name=rel_name,
                    target_schema=target_schema,
                    target_id=target_id,
                    fields=fields,
                )
                continue

            if rel_name in TEMPLATE_GROUP_FOR_INSTANCES_REL_MAP:
                await self._handle_group_for_instances_relationship(
                    template=template,
                    template_rel_name=rel_name,
                    instance_rel_name=TEMPLATE_GROUP_FOR_INSTANCES_REL_MAP[rel_name],
                    fields=fields,
                )
                continue

            if rel_name in fields:
                continue

            if rel_schema.kind not in {RelationshipKind.ATTRIBUTE, RelationshipKind.GENERIC, RelationshipKind.PROFILE}:
                continue

            if rel_name == OBJECT_TEMPLATE_RELATIONSHIP_NAME:
                continue

            relationship = template.get_relationship(name=rel_name)
            if rel_schema.cardinality == RelationshipCardinality.ONE:
                if peer := await relationship.get_peer(db=self.db):
                    fields[rel_name] = {"id": peer.id}
            elif peers := await relationship.get_peers(db=self.db):
                fields[rel_name] = [{"id": peer_id} for peer_id in peers]

    async def _handle_group_for_instances_relationship(
        self, template: CoreObjectTemplate, template_rel_name: str, instance_rel_name: str, fields: dict[str, Any]
    ) -> None:
        """Translate a template-side `*_for_instances` field into instance group membership.

        Reads peers set on the template's _for_instances relationship and writes them under the matching real
        group-membership relationship name on the new instance.
        """
        if instance_rel_name in fields:
            return
        relationship = template.get_relationship(name=template_rel_name)
        if peers := await relationship.get_peers(db=self.db):
            fields[instance_rel_name] = [{"id": peer_id} for peer_id in peers]

    async def _handle_pool_relationship(
        self,
        template: CoreObjectTemplate,
        pool_rel_name: str,
        target_schema: MainSchemaTypes,
        target_id: str,
        fields: dict[str, Any],
    ) -> None:
        """Allocate from pool and set the original relationship or attribute.

        A number pool with an allocation scope is named by `from_pool` on the attribute instead, so that the node
        draws within its division.
        """
        original_name = pool_rel_name.removesuffix(RESOURCE_POOL_REL_SUFFIX)
        given = fields.get(original_name)
        is_attribute = original_name in target_schema.attribute_names

        if original_name in fields and not (is_attribute and gives_only_properties(value=given)):
            return

        pool_relationship = template.get_relationship(name=pool_rel_name)

        if is_attribute:
            pool = await pool_relationship.get_peer(db=self.db)
            # if this pool has an allocation_scope, set {from_pool:...} and count on object creation
            # to handle the correct scope after all template values are set
            if (
                pool is not None
                and not AllocationScope.from_stored(
                    value=pool.get_attribute("allocation_scope").value, pool=pool.get_id()
                ).is_empty
            ):
                fields[original_name] = {"from_pool": {"id": pool.get_id()}, **(given or {})}
                return
            # Number pool: allocate a value for the attribute
            allocated_value = await self.pool_allocator.allocate_for_attribute(
                pool_relationship=pool_relationship,
                target_schema=target_schema,
                attribute_name=original_name,
                identifier=target_id,
            )
            if allocated_value is not None and pool is not None:
                fields[original_name] = {"value": allocated_value, **(given or {})}
                self._allocated_attribute_pools[original_name] = pool.get_id()
            elif pool is not None:
                self._pool_pending_fields.add(original_name)
            return
        # IP pool: allocate a node for the relationship
        allocated = await self.pool_allocator.allocate_for_relationship(
            pool_relationship=pool_relationship, identifier=target_id
        )
        if allocated:
            pool_node = await pool_relationship.get_peer(db=self.db, raise_on_error=True)
            fields[original_name] = {"peer": allocated, "_relation__source": pool_node.id}
        elif await pool_relationship.get_peer(db=self.db):
            self._pool_pending_fields.add(original_name)

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar, Protocol, TypeVar, cast, overload

from infrahub_sdk.template.exceptions import JinjaTemplateError
from infrahub_sdk.utils import is_valid_uuid
from infrahub_sdk.uuidt import UUIDT

from infrahub.computed_attribute.jinja2 import InfrahubJinja2Template
from infrahub.core import registry
from infrahub.core.changelog.models import AttributeChangelog, NodeChangelog
from infrahub.core.constants import (
    GLOBAL_BRANCH_NAME,
    OBJECT_TEMPLATE_RELATIONSHIP_NAME,
    POOL_TRACKED_ATTRIBUTE_KINDS,
    SYSTEM_USER_ID,
    BranchSupportType,
    ComputedAttributeKind,
    MetadataOptions,
    MutationAction,
    PoolRecordProvenance,
    RelationshipCardinality,
    RelationshipKind,
)
from infrahub.core.constants.schema import NodeProperty, SchemaElementPathType
from infrahub.core.metadata.interface import MetadataInterface
from infrahub.core.metadata.model import MetadataInfo
from infrahub.core.mutation_context import NodeMutationContext
from infrahub.core.ownership.input import PROFILE_SOURCE_RULE, SOURCE_RULE, check_field_owner_kinds
from infrahub.core.ownership.models import NODE_TARGET_SOURCES_HOLDER
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.protocols_base import CoreNode
from infrahub.core.query.node import (
    NodeCheckIDQuery,
    NodeCreateAllQuery,
    NodeDeleteQuery,
    NodeListGetAttributeQuery,
    NodeUpdateMetadataQuery,
)
from infrahub.core.query.node_agnostic_retirement import RetireNodeAgnosticFieldsQuery
from infrahub.core.query.resource_manager import TrackingPool
from infrahub.core.schema import (
    AttributeSchema,
    NodeSchema,
    NonGenericSchemaTypes,
    ProfileSchema,
    RelationshipSchema,
    TemplateSchema,
)
from infrahub.core.timestamp import Timestamp
from infrahub.exceptions import InitializationError, NodeNotFoundError, ValidationError
from infrahub.pools.attribute_pool_applier import LoadedNodePoolApplier
from infrahub.pools.attribute_pool_applier_factory import build_attribute_pool_applier
from infrahub.pools.default_allocator import DefaultPoolAllocator
from infrahub.pools.noop_allocator import NoOpPoolAllocator
from infrahub.pools.pool_kinds import is_resource_pool_schema
from infrahub.profiles.data_reader import ProfileDataReader
from infrahub.profiles.mandatory_fields_checker import ProfilesMandatoryFieldGetter
from infrahub.profiles.node_applier import NodeProfilesApplier
from infrahub.templates.node_applier import NodeTemplateApplier, TemplatePoolFields, get_relationship_names_to_read
from infrahub.types import ATTRIBUTE_TYPES

from ...graphql.constants import KIND_GRAPHQL_FIELD_NAME
from ...log import get_logger
from ..attribute import BaseAttribute
from ..query.relationship import RelationshipDeleteAllQuery
from ..relationship import RelationshipManager
from .base import BaseNode, BaseNodeMeta, BaseNodeOptions
from .node_property_attribute import DisplayLabel, HumanFriendlyIdentifier

if TYPE_CHECKING:
    from collections.abc import Collection, Sequence
    from typing import Self

    from infrahub.core.branch import Branch
    from infrahub.core.protocols import CoreObjectTemplate
    from infrahub.core.relationship import Relationship
    from infrahub.core.schema.schema_branch import SchemaBranch
    from infrahub.database import InfrahubDatabase
    from infrahub.pools.attribute_pool_applier import AttributePoolApplierInterface

SchemaProtocol = TypeVar("SchemaProtocol")


class HasRelationshipFields(Protocol):
    @property
    def relationship_fields(self) -> dict[str, set[str]]: ...


# ---------------------------------------------------------------------------------------
# Type of Nodes
#  - Core node, wo/ branch : Branch, MergeRequest, Comment
#  - Core node, w/ branch : Repository, GQLQuery, Permission, Account, Groups, Schema
#  - Location Node : Location,
#  - Select Node : Status, Role, Manufacturer etc ..
#  -
# ---------------------------------------------------------------------------------------

log = get_logger()

JINJA2_ALLOWED_PATH_TYPES = (
    SchemaElementPathType.ATTR_WITH_PROP
    | SchemaElementPathType.REL_ONE_MANDATORY_ATTR_WITH_PROP
    | SchemaElementPathType.REL_ONE_OPTIONAL_ATTR_WITH_PROP
)


def _build_peer_stub(relationship: Relationship) -> dict[str, Any]:
    """Build the minimal peer payload preloaded on a node's GraphQL response.

    The concrete kind is included when known so that a consumer resolving an
    abstract GraphQL type does not have to hydrate the peer to learn it.
    """
    stub: dict[str, Any] = {"id": relationship.peer_id}
    peer_kind = relationship.get_concrete_peer_kind()
    if peer_kind:
        stub[KIND_GRAPHQL_FIELD_NAME] = peer_kind
    return stub


def _requests_pool(value: Any) -> bool:
    """Whether the GraphQL value of an attribute asks for its value to be drawn from a resource pool."""
    return isinstance(value, dict) and "from_pool" in value


def _changes_a_tracked_number(attribute: BaseAttribute, value: dict[str, Any], held_value: Any) -> bool:
    """Whether the GraphQL value changes a saved number that a pool may track, without naming a pool."""
    return (
        attribute.schema.kind in POOL_TRACKED_ATTRIBUTE_KINDS
        and "value" in value
        and "from_pool" not in value
        and attribute.id is not None
        and attribute.value != held_value
    )


def _resets_a_tracked_number(attribute: BaseAttribute, value: dict[str, Any]) -> bool:
    """Whether the GraphQL value resets a saved number that a pool may track to its default, without naming a pool."""
    return (
        attribute.schema.kind in POOL_TRACKED_ATTRIBUTE_KINDS
        and "is_default" in value
        and "value" not in value
        and "from_pool" not in value
        and attribute.id is not None
    )


def _owner_path(field_name: str) -> str:
    """Return the path that an error gives for the `owner` property of a field."""
    return f"{field_name}.{NodeProperty.OWNER.value}"


class Node(BaseNode, MetadataInterface, metaclass=BaseNodeMeta):
    ATTRIBUTES_OF_COMPUTED_FIELDS: ClassVar[dict[str, tuple[str, ...]]] = {}
    """For each field that this class computes for a GraphQL response, the attributes from which it computes the value."""

    @classmethod
    def __init_subclass_with_meta__(
        cls, _meta: BaseNodeOptions | None = None, default_filter: None = None, **options: dict[str, Any]
    ) -> None:
        if not _meta:
            _meta = BaseNodeOptions(cls)

        _meta.default_filter = default_filter
        super().__init_subclass_with_meta__(_meta=_meta, **options)

    def __init__(self, schema: NodeSchema | ProfileSchema | TemplateSchema, branch: Branch, at: Timestamp) -> None:
        super().__init__()
        self._schema: NodeSchema | ProfileSchema | TemplateSchema = schema
        self._branch: Branch = branch
        self._at: Timestamp = at
        self._existing: bool = False
        self._metadata = MetadataInfo()

        self.id: str = None
        self.db_id: str = None

        self._source: Node | None = None
        self._owner: Node | None = None
        self._is_protected: bool = None
        self._computed_jinja2_attributes: list[str] = []
        self._profile_provided_attrs: set[str] = set()
        self._profile_provided_rels: set[str] = set()

        self._display_label: DisplayLabel | None = None
        self._human_friendly_id: HumanFriendlyIdentifier | None = None

        # Lists of attributes and relationships names
        self._attributes: list[str] = []
        self._relationships: list[str] = []
        self._node_changelog: NodeChangelog | None = None
        self._mutation_context: NodeMutationContext | None = None
        self._object_template: CoreObjectTemplate | None = None
        self._template_field_names: set[str] = set()
        """The fields whose value or peers the object template copied, which the template gives its sources to."""

    def _set_created_at(self, value: Timestamp | None) -> None:
        self._metadata.created_at = value

    def _set_created_by(self, value: str | None) -> None:
        self._metadata.created_by = value

    def _set_updated_at(self, value: Timestamp | None) -> None:
        self._metadata.updated_at = value

    def _set_updated_by(self, value: str | None) -> None:
        self._metadata.updated_by = value

    def _get_created_at(self) -> Timestamp | None:
        return self._metadata.created_at

    def _get_created_by(self) -> str | None:
        return self._metadata.created_by

    def _get_updated_at(self) -> Timestamp | None:
        return self._metadata.updated_at

    def _get_updated_by(self) -> str | None:
        return self._metadata.updated_by

    def get_schema(self) -> NonGenericSchemaTypes:
        return self._schema

    def get_branch(self) -> Branch:
        return self._branch

    def get_kind(self) -> str:
        """Return the main Kind of the Object."""
        return self._schema.kind

    def get_id(self) -> str:
        """Return the ID of the node.

        Raises:
            InitializationError: When the node has not been saved yet and doesn't have an id.

        """
        if self.id:
            return self.id

        raise InitializationError("The node has not been saved yet and doesn't have an id")

    def get_attribute(self, name: str) -> BaseAttribute:
        attribute = getattr(self, name, None)
        if not isinstance(attribute, BaseAttribute):
            raise ValueError(f"{name} is not an attribute of {self.get_kind()}")
        return attribute

    def get_relationship(self, name: str) -> RelationshipManager:
        relationship = getattr(self, name, None)
        if not isinstance(relationship, RelationshipManager):
            raise ValueError(f"{name} is not a relationship of {self.get_kind()}")
        return relationship

    def mark_relationships_as_fetched(self, names: set[str] | None = None) -> None:
        """Record that the peers of these relationships have already been read.

        `names` restricts the marking to the relationships bearing one of these names; without it
        every relationship of this node is marked.

        A relationship marked this way is not read from the database on its first access. Only mark
        them when the peers they hold are known to match the database, or when this node is a preview
        that is never saved.
        """
        for rel_name in self._relationships:
            if names is not None and rel_name not in names:
                continue
            self.get_relationship(rel_name).has_fetched_relationships = True

    def get_relationship_by_identifier(self, identifier: str) -> RelationshipManager:
        for rel_schema in self._schema.relationships:
            if rel_schema.identifier == identifier:
                return self.get_relationship(rel_schema.name)
        raise ValueError(f"Unable to find the relationship with the identifier {identifier} for {self.get_kind()}")

    def uses_profiles(self) -> bool:
        for attr_name in self.get_schema().attribute_names:
            try:
                node_attr = self.get_attribute(attr_name)
            except ValueError:
                continue
            if node_attr and node_attr.is_from_profile:
                return True
        return False

    async def get_hfid(self, db: InfrahubDatabase, include_kind: bool = False) -> list[str] | None:
        """Return the Human friendly id of the node."""
        if not self._schema.human_friendly_id:
            return None

        hfid_values: list[str] | None = None
        if self._human_friendly_id:
            hfid_values = self._human_friendly_id.get_value(node=self, at=self._at)
        if not hfid_values:
            hfid_values = [await self.get_path_value(db=db, path=item) for item in self._schema.human_friendly_id]

        hfid = [value for value in hfid_values if value is not None]
        return [self.get_kind()] + hfid if include_kind else hfid

    async def get_hfid_as_string(self, db: InfrahubDatabase, include_kind: bool = False) -> str | None:
        """Return the Human friendly id of the node in string format separated with a dunder (__) ."""
        hfid = await self.get_hfid(db=db, include_kind=include_kind)
        if not hfid:
            return None
        return "__".join(hfid)

    def has_human_friendly_id(self) -> bool:
        return self._human_friendly_id is not None

    async def add_human_friendly_id(self, db: InfrahubDatabase) -> None:
        if self._human_friendly_id:
            return

        self._human_friendly_id = HumanFriendlyIdentifier(
            node_schema=self._schema, template=self._schema.human_friendly_id
        )
        await self._human_friendly_id.compute(db=db, node=self)

    async def get_display_label(self, db: InfrahubDatabase) -> str:
        if self._display_label is not None:
            if value := self._display_label.get_value(node=self, at=self._at):
                return value
            # Stored value is empty do not compute on the fly to avoid recomputation trigger issues
            if self._schema.display_label:
                return ""

        if not self._schema.display_label:
            return repr(self)

        # This should only happens for "virtual" nodes (that never exist inside the db)
        display_label = DisplayLabel(node_schema=self._schema, template=self._schema.display_label)
        await display_label.compute(db=db, node=self)
        return display_label.get_value(node=self, at=self._at) or ""

    def has_display_label(self) -> bool:
        return self._display_label is not None

    def has_label_depending_on_relationship(self, name: str) -> bool:
        """Whether the display label or HFID of this node's schema reads the named relationship."""
        label_definitions = (
            DisplayLabel(node_schema=self._schema, template=self._schema.display_label),
            HumanFriendlyIdentifier(node_schema=self._schema, template=self._schema.human_friendly_id),
        )
        return any(name in definition.node_relationships for definition in label_definitions)

    def get_relationship_names_to_compute_labels(self, fields: Collection[str]) -> set[str]:
        """Return the relationships that `fields` needs to compute the display label or the HFID without a stored value."""
        names: set[str] = set()
        if "hfid" in fields and self.hfid_needs_read():
            names.update(
                HumanFriendlyIdentifier(
                    node_schema=self._schema, template=self._schema.human_friendly_id
                ).node_relationships
            )
        if "display_label" in fields and self.display_label_needs_read():
            names.update(DisplayLabel(node_schema=self._schema, template=self._schema.display_label).node_relationships)
        return names

    async def compute_labels(self, db: InfrahubDatabase) -> None:
        """Recompute the display label and HFID from the node's current fields, without saving them."""
        if self._display_label:
            await self._display_label.compute(db=db, node=self)
        if self._human_friendly_id:
            await self._human_friendly_id.compute(db=db, node=self)

    def display_label_needs_read(self) -> bool:
        """Whether returning the display label computes it from the node's fields instead of the stored value."""
        return bool(self._schema.display_label) and self._display_label is None

    def hfid_needs_read(self) -> bool:
        """Whether returning the HFID resolves its schema paths instead of returning the stored value."""
        return bool(self._schema.human_friendly_id) and self.get_materialized_hfid() is None

    def get_materialized_hfid(self) -> list[str] | None:
        """Return the HFID this node holds, as loaded from storage or computed by a save, without reading or computing it.

        None when the node was loaded without its HFID, holds an empty one, or its kind defines none.
        """
        if not self._schema.human_friendly_id or not self._human_friendly_id:
            return None
        return self._human_friendly_id.get_value(node=self, at=self._at) or None

    async def add_display_label(self, db: InfrahubDatabase) -> None:
        if self._display_label:
            return

        self._display_label = DisplayLabel(node_schema=self._schema, template=self._schema.display_label)
        await self._display_label.compute(db=db, node=self)

    async def get_path_value(self, db: InfrahubDatabase, path: str) -> Any:
        schema_path = self._schema.parse_schema_path(
            path=path, schema=db.schema.get_schema_branch(name=self._branch.name)
        )

        if not schema_path.has_property:
            raise ValueError(f"Unable to retrieve the value of a path without property {path!r} on {self.get_kind()!r}")

        if (
            schema_path.is_type_relationship
            and schema_path.relationship_schema.cardinality == RelationshipCardinality.MANY
        ):
            raise ValueError(
                f"Unable to retrieve the value of a path on a relationship of cardinality many {path!r} on {self.get_kind()!r}"
            )

        if schema_path.is_type_attribute:
            attr = getattr(self, schema_path.attribute_schema.name)
            return getattr(attr, schema_path.attribute_property_name)

        if schema_path.is_type_relationship:
            relm: RelationshipManager = getattr(self, schema_path.relationship_schema.name)
            await relm.resolve(db=db)
            node = await relm.get_peer(db=db)
            if node is None:
                return None
            attr = getattr(node, schema_path.attribute_schema.name)
            return getattr(attr, schema_path.attribute_property_name)

        raise ValueError(f"Unable to retrieve value for unsupported schema path type {path!r} on {self.get_kind()!r}")

    def get_labels(self) -> list[str]:
        """Return the labels for this object, composed of the kind.

        and the list of Generic this object is inheriting from.

        """
        return self._schema.get_labels()

    def get_branch_based_on_support_type(self) -> Branch:
        """If the attribute is branch aware, return the Branch object associated with this attribute.

        If the attribute is branch agnostic return the Global Branch.

        Returns:
            Branch:

        """
        if self._schema.branch == BranchSupportType.AGNOSTIC:
            return registry.get_global_branch()
        return self._branch

    def __repr__(self) -> str:
        v = f"{self.get_kind()}(ID: {self.id!s})"
        return v if self._existing else f"{v}[NEW]"

    @property
    def has_changelog(self) -> bool:
        return self._node_changelog is not None

    @property
    def node_changelog(self) -> NodeChangelog:
        if self._node_changelog:
            return self._node_changelog

        raise InitializationError("The node has not been saved so no changelog exists")

    def record_mutation_write(self, node: Node, action: MutationAction) -> None:
        """Record a node the mutation writes besides this one, with the action applied, so it gets its own event."""
        if self._mutation_context is None:
            self._mutation_context = NodeMutationContext()
        self._mutation_context.record(node=node, action=action)

    @overload
    @classmethod
    async def init(
        cls,
        schema: NodeSchema | ProfileSchema | TemplateSchema | str,
        db: InfrahubDatabase,
        branch: Branch | str | None = ...,
        at: Timestamp | str | None = ...,
    ) -> Self: ...

    @overload
    @classmethod
    async def init(
        cls,
        schema: type[SchemaProtocol],
        db: InfrahubDatabase,
        branch: Branch | str | None = ...,
        at: Timestamp | str | None = ...,
    ) -> SchemaProtocol: ...

    @classmethod
    async def init(
        cls,
        schema: NodeSchema | ProfileSchema | TemplateSchema | str | type[SchemaProtocol],
        db: InfrahubDatabase,
        branch: Branch | str | None = None,
        at: Timestamp | str | None = None,
    ) -> Self | SchemaProtocol:
        attrs: dict[str, Any] = {}

        branch = await registry.get_branch(branch=branch, db=db)

        if isinstance(schema, NodeSchema | ProfileSchema | TemplateSchema):
            attrs["schema"] = schema
        elif isinstance(schema, str):
            # TODO need to raise a proper exception for this, right now it will raise a generic ValueError
            attrs["schema"] = db.schema.get(name=schema, branch=branch)
        elif isinstance(schema, type) and issubclass(schema, CoreNode):
            attrs["schema"] = db.schema.get(name=schema.__name__, branch=branch)
        else:
            raise ValueError(
                f"Invalid schema provided {type(schema)}, expected NodeSchema, ProfileSchema or TemplateSchema"
            )

        attrs["branch"] = branch
        attrs["at"] = Timestamp(at)

        return cls(**attrs)

    async def _read_object_template(self, db: InfrahubDatabase, object_template_field: dict) -> CoreObjectTemplate:
        """Read the template this node is created from, together with the relationships it is read for."""
        branch = self.get_branch_based_on_support_type()
        template: CoreObjectTemplate = await registry.manager.find_object(
            db=db,
            kind=self._schema.get_relationship(name=OBJECT_TEMPLATE_RELATIONSHIP_NAME).peer,
            id=object_template_field.get("id"),
            hfid=object_template_field.get("hfid"),
            branch=branch,
        )
        await registry.manager.prefetch_relationships(
            db=db,
            nodes=[cast("Node", template)],
            names=get_relationship_names_to_read(schema=template.get_schema()),
            branch=branch,
            include_metadata=MetadataOptions.SOURCE,
        )
        return template

    async def handle_object_template(
        self, fields: dict, db: InfrahubDatabase, errors: list, process_pools: bool = True
    ) -> TemplatePoolFields:
        """Fill the `fields` parameters with values from an object template if one is in use.

        The template is read from the database unless `_object_template` already holds the one to apply.

        Returns which fields the template left for a pool, allocated and pending.
        """
        object_template_field = fields.get(OBJECT_TEMPLATE_RELATIONSHIP_NAME)
        if not object_template_field:
            return TemplatePoolFields()

        try:
            template: CoreObjectTemplate = self._object_template or await self._read_object_template(
                db=db, object_template_field=object_template_field
            )
        except NodeNotFoundError:
            errors.append(
                ValidationError(
                    {
                        f"{OBJECT_TEMPLATE_RELATIONSHIP_NAME}": (
                            "Unable to find the object template in the database "
                            f"'{object_template_field.get('id') or object_template_field.get('hfid')}'"
                        )
                    }
                )
            )
            return TemplatePoolFields()

        self._object_template = template
        # Hand the template over as the node it is: it has just been read, and the relationship layer
        # links a node it is given directly, where an id would send it back to the database. The rest
        # of the payload is kept, as it carries the metadata of the relationship.
        fields[OBJECT_TEMPLATE_RELATIONSHIP_NAME] = {**object_template_field, "id": template}
        pool_allocator = DefaultPoolAllocator(db=db, branch=self._branch) if process_pools else NoOpPoolAllocator()
        applier = NodeTemplateApplier(db=db, branch=self._branch, pool_allocator=pool_allocator)
        applied = await applier.apply(
            template=template, target_schema=self._schema, target_id=self.id, user_fields=fields
        )

        for key, value in applied.fields.items():
            # The applier gives a new value to each field that it fills, and keeps the user value of the others.
            if value is not fields.get(key):
                self._template_field_names.add(key)
        # The applier puts the user fields over the template fields, so its result replaces them.
        fields.update(applied.fields)

        return applied.pools

    async def _get_profile_provided_mandatory_fields(
        self, fields: dict[str, Any], profiles_mandatory_field_getter: ProfilesMandatoryFieldGetter | None
    ) -> tuple[set[str], set[str]]:
        if (
            profiles_mandatory_field_getter is None
            or not isinstance(self._schema, NodeSchema)
            or "profiles" not in fields
        ):
            return set(), set()

        mandatory_attrs_to_check = [a for a in self._schema.mandatory_attribute_names if a not in fields]
        mandatory_rels_to_check = [r for r in self._schema.mandatory_relationship_names if r not in fields]
        if not mandatory_attrs_to_check and not mandatory_rels_to_check:
            return set(), set()

        return await profiles_mandatory_field_getter.get_mandatory_fields_from_profiles(
            schema=self._schema,
            profiles_data=fields.get("profiles"),
            mandatory_attr_names=mandatory_attrs_to_check,
            mandatory_rel_names=mandatory_rels_to_check,
            # A number pool may read the profiles again to choose the division, so read them once for both.
            read_every_field=any(
                attr_schema.kind == "NumberPool" or _requests_pool(fields.get(attr_schema.name))
                for attr_schema in self._schema.attributes
            ),
        )

    async def _process_fields(
        self,
        fields: dict,
        db: InfrahubDatabase,
        pool_applier: AttributePoolApplierInterface,
        profiles_mandatory_field_getter: ProfilesMandatoryFieldGetter | None,
        process_pools: bool = True,
        user_id: str = SYSTEM_USER_ID,
    ) -> None:
        if "_source" in fields:
            self._source = fields["_source"]
        if "_owner" in fields:
            self._owner = fields["_owner"]

        # -------------------------------------------
        # Validate Input
        # -------------------------------------------
        valid_input_names = set(self._schema.valid_input_names)
        if "updated_at" in fields and "updated_at" not in valid_input_names:
            # FIXME: Allow users to use "updated_at" named attributes until we have proper metadata handling
            fields.pop("updated_at")
        for field_name in fields:
            if field_name not in valid_input_names:
                log.error(f"{field_name} is not a valid input for {self.get_kind()}")

        errors = []
        # Backfill fields with the ones from the template if there's one
        template_pools = await self.handle_object_template(
            fields=fields, db=db, errors=errors, process_pools=process_pools
        )

        if not self._existing:
            (
                self._profile_provided_attrs,
                self._profile_provided_rels,
            ) = await self._get_profile_provided_mandatory_fields(
                fields=fields, profiles_mandatory_field_getter=profiles_mandatory_field_getter
            )

            errors.extend(
                self._validate_mandatory_attributes(fields=fields, pool_pending_fields=template_pools.pending)
            )
            errors.extend(
                self._validate_mandatory_relationships(fields=fields, pool_pending_fields=template_pools.pending)
            )

            if errors:
                raise ValidationError(errors)

            if self._schema.is_node_schema:
                schema_branch = db.schema.get_schema_branch(self.get_branch_based_on_support_type().name)
                local_targets = schema_branch.computed_attributes.get_local_jinja2_targets(kind=self._schema.kind)
                self._computed_jinja2_attributes = [t.attribute.name for t in local_targets]

        # -------------------------------------------
        # Generate Attribute and Relationship and assign them
        # -------------------------------------------
        pooled_attributes: list[BaseAttribute] = []
        errors.extend(await self._process_fields_relationships(fields=fields, db=db))
        errors.extend(
            await self._process_fields_attributes(
                fields=fields,
                db=db,
                process_pools=process_pools,
                pooled_attributes=pooled_attributes,
                template_pools=template_pools,
            )
        )

        if errors:
            raise ValidationError(errors)

        errors.extend(
            await self._apply_pools(
                attributes=pooled_attributes,
                pool_applier=pool_applier,
                process_pools=process_pools,
                template_pools=template_pools,
                user_id=user_id,
            )
        )

        if errors:
            raise ValidationError(errors)

        # Check if any post processor have been defined
        # A processor can be used for example to assigne a default value
        for name in self._attributes + self._relationships:
            if hasattr(self, f"process_{name}"):
                await getattr(self, f"process_{name}")(db=db)

    def _validate_mandatory_attributes(self, fields: dict, pool_pending_fields: set[str]) -> list[ValidationError]:
        """Validate that all mandatory attributes are provided."""
        errors: list[ValidationError] = []
        for mandatory_attr in self._schema.mandatory_attribute_names:
            if (
                mandatory_attr not in fields
                and mandatory_attr not in self._profile_provided_attrs
                and mandatory_attr not in pool_pending_fields
            ):
                if self._schema.is_node_schema:
                    mandatory_attribute = self._schema.get_attribute(name=mandatory_attr)
                    if (
                        mandatory_attribute.computed_attribute
                        and mandatory_attribute.computed_attribute.kind == ComputedAttributeKind.JINJA2
                    ):
                        continue

                    if mandatory_attribute.kind == "NumberPool":
                        continue

                errors.append(ValidationError({mandatory_attr: f"{mandatory_attr} is mandatory for {self.get_kind()}"}))
        return errors

    def _validate_mandatory_relationships(self, fields: dict, pool_pending_fields: set[str]) -> list[ValidationError]:
        """Validate that all mandatory relationships are provided."""
        errors: list[ValidationError] = [
            ValidationError({mandatory_rel: f"{mandatory_rel} is mandatory for {self.get_kind()}"})
            for mandatory_rel in self._schema.mandatory_relationship_names
            if mandatory_rel not in fields
            and mandatory_rel not in self._profile_provided_rels
            and mandatory_rel not in pool_pending_fields
        ]
        return errors

    async def _process_fields_relationships(self, fields: dict, db: InfrahubDatabase) -> list[ValidationError]:
        errors: list[ValidationError] = []

        for rel_schema in self._schema.relationships:
            self._relationships.append(rel_schema.name)

            # Check if there is a more specific generator present
            # Otherwise use the default generator
            generator_method_name = "_generate_relationship_default"
            if hasattr(self, f"generate_{rel_schema.name}"):
                generator_method_name = f"generate_{rel_schema.name}"

            generator_method = getattr(self, generator_method_name)
            try:
                setattr(
                    self,
                    rel_schema.name,
                    await generator_method(
                        db=db, name=rel_schema.name, schema=rel_schema, data=fields.get(rel_schema.name)
                    ),
                )
            except ValidationError as exc:
                errors.append(exc)

        return errors

    async def _process_fields_attributes(
        self,
        fields: dict,
        db: InfrahubDatabase,
        process_pools: bool,
        pooled_attributes: list[BaseAttribute],
        template_pools: TemplatePoolFields | None = None,
    ) -> list[ValidationError]:
        """Set each attribute from the fields, leaving any number pool to be applied afterwards.

        A new node's attributes that name a pool are added to `pooled_attributes`, for the pool to be applied once
        every field is set.
        """
        errors: list[ValidationError] = []

        for attr_schema in self._schema.attributes:
            self._attributes.append(attr_schema.name)
            if not self._existing and attr_schema.name in self._computed_jinja2_attributes:
                continue

            # Check if there is a more specific generator present
            # Otherwise use the default generator
            generator_method_name = "_generate_attribute_default"
            if hasattr(self, f"generate_{attr_schema.name}"):
                generator_method_name = f"generate_{attr_schema.name}"

            generator_method = getattr(self, generator_method_name)
            try:
                setattr(
                    self,
                    attr_schema.name,
                    await generator_method(
                        db=db, name=attr_schema.name, schema=attr_schema, data=fields.get(attr_schema.name)
                    ),
                )
                if not self._existing:
                    attribute: BaseAttribute = getattr(self, attr_schema.name)
                    allocated_pool_id = template_pools.allocated.get(attr_schema.name) if template_pools else None
                    if allocated_pool_id is not None:
                        # The template drew the number already; naming the pool here records which
                        # one accounts for it, it does not ask for a second number.
                        attribute.from_pool = {"id": allocated_pool_id}
                        attribute.tracking_pool = TrackingPool(
                            pool_id=allocated_pool_id, provenance=PoolRecordProvenance.ALLOCATED
                        )
                    elif attribute.from_pool is not None or attribute.schema.kind == "NumberPool":
                        pooled_attributes.append(attribute)
                        continue

                    if self._skips_validation(attribute=attribute, template_pools=template_pools):
                        continue

                    if process_pools or attribute.from_pool is None:
                        attribute.validate(value=attribute.value, name=attribute.name, schema=attribute.schema)
            except ValidationError as exc:
                errors.append(exc)

        return errors

    async def _apply_pools(
        self,
        attributes: list[BaseAttribute],
        pool_applier: AttributePoolApplierInterface,
        process_pools: bool,
        template_pools: TemplatePoolFields | None,
        user_id: str,
    ) -> list[ValidationError]:
        """Apply the pool each attribute names, now that every field of the node is set, then validate its value.

        The division of a scoped pool is read from the other fields, which is why this waits for all of them.
        """
        errors: list[ValidationError] = []
        for attribute in attributes:
            try:
                await pool_applier.apply(node=self, attribute=attribute, allocate=process_pools, user_id=user_id)
                if process_pools and not self._skips_validation(attribute=attribute, template_pools=template_pools):
                    attribute.validate(value=attribute.value, name=attribute.name, schema=attribute.schema)
            except ValidationError as exc:
                errors.append(exc)
        return errors

    def _skips_validation(self, attribute: BaseAttribute, template_pools: TemplatePoolFields | None) -> bool:
        """Whether the attribute's value is left unvalidated because a profile or a template pool provides it later."""
        return attribute.name in self._profile_provided_attrs or bool(
            template_pools and attribute.name in template_pools.pending
        )

    def _has_pending_pool_dependency(self, schema_branch: SchemaBranch, jinja_template: InfrahubJinja2Template) -> bool:
        """Whether the template reads a local pool-sourced attribute whose value is not allocated yet.

        Such a macro cannot be rendered until the pool allocation has taken place and must be skipped.
        """
        for variable in jinja_template.get_variables():
            attribute_path = schema_branch.validate_schema_path(
                node_schema=self._schema, path=variable, allowed_path_types=JINJA2_ALLOWED_PATH_TYPES
            )
            if attribute_path.is_type_attribute:
                attribute = self.get_attribute(attribute_path.active_attribute_schema.name)
                if attribute.from_pool and attribute.value is None:
                    return True
        return False

    async def _resolve_jinja2_variables(
        self,
        db: InfrahubDatabase,
        schema_branch: SchemaBranch,
        jinja_template: InfrahubJinja2Template,
    ) -> dict[str, Any]:
        """Resolve Jinja2 template variables from local attributes and relationship peers."""
        variables: dict[str, Any] = {}

        for variable in jinja_template.get_variables():
            attribute_path = schema_branch.validate_schema_path(
                node_schema=self._schema, path=variable, allowed_path_types=JINJA2_ALLOWED_PATH_TYPES
            )
            if attribute_path.is_type_relationship:
                relationship = self.get_relationship(attribute_path.active_relationship_schema.name)
                if peer := await relationship.get_peer(db=db, raise_on_error=False):
                    peer_attribute = peer.get_attribute(attribute_path.active_attribute_schema.name)
                    variables[variable] = peer_attribute.get_property(attribute_path.active_attribute_property_name)
                else:
                    variables[variable] = None
            elif attribute_path.is_type_attribute:
                attribute = self.get_attribute(attribute_path.active_attribute_schema.name)
                variables[variable] = attribute.get_property(attribute_path.active_attribute_property_name)

        return variables

    async def _process_macros(self, db: InfrahubDatabase) -> None:
        schema_branch = db.schema.get_schema_branch(self._branch.name)
        errors = []
        # Macros are iterated in dependency order, so a prerequisite is always seen before the
        # macros that reference it. Skipping cascades: a macro whose dependency was skipped for an
        # unallocated pool cannot render either and is deferred until the allocation happens.
        skipped: set[str] = set()
        for macro in self._computed_jinja2_attributes:
            attr_schema = self._schema.get_attribute(name=macro)
            if not attr_schema.computed_attribute:
                errors.append(
                    ValidationError({macro: f"{macro} is missing computational_logic for macro ({attr_schema.kind})"})
                )
                continue
            if not attr_schema.computed_attribute.jinja2_template:
                errors.append(
                    ValidationError({macro: f"{macro} is missing computational_logic for macro ({attr_schema.kind})"})
                )
                continue

            jinja_template = InfrahubJinja2Template(template=attr_schema.computed_attribute.jinja2_template)
            if jinja_template.get_referenced_root_fields() & skipped or self._has_pending_pool_dependency(
                schema_branch=schema_branch, jinja_template=jinja_template
            ):
                skipped.add(macro)
                continue

            variables = await self._resolve_jinja2_variables(
                db=db, schema_branch=schema_branch, jinja_template=jinja_template
            )
            content = await jinja_template.render(variables=variables)

            generator_method_name = "_generate_attribute_default"
            if hasattr(self, f"generate_{attr_schema.name}"):
                generator_method_name = f"generate_{attr_schema.name}"

            generator_method = getattr(self, generator_method_name)
            try:
                setattr(
                    self,
                    attr_schema.name,
                    await generator_method(db=db, name=attr_schema.name, schema=attr_schema, data=content),
                )
                attribute = getattr(self, attr_schema.name)

                attribute.validate(value=attribute.value, name=attribute.name, schema=attribute.schema)
            except ValidationError as exc:
                errors.append(exc)

        if errors:
            raise ValidationError(errors)

    async def _recompute_local_jinja2(
        self,
        db: InfrahubDatabase,
        fields: list[str] | None,
        node_changelog: NodeChangelog,
        update_at: Timestamp,
        user_id: str,
    ) -> None:
        """Recompute local Jinja2 computed attributes whose dependencies were modified.

        Cascades through local chained dependencies: if computed attribute A on this node
        depends on computed attribute B on the same node, and B was just recomputed, A will
        also be recomputed. Cross-node cascading is handled by async Prefect automations.
        """
        schema_branch = db.schema.get_schema_branch(name=self.get_branch_based_on_support_type().name)

        targets = schema_branch.computed_attributes.get_local_jinja2_targets(kind=self._schema.kind, updates=fields)
        if not targets:
            return

        failed_attributes: set[str] = set()

        for target in targets:
            attr_schema = self._schema.get_attribute(name=target.attribute.name)
            if not attr_schema.computed_attribute or not attr_schema.computed_attribute.jinja2_template:
                continue

            jinja_template = InfrahubJinja2Template(template=attr_schema.computed_attribute.jinja2_template)

            referenced_attributes = jinja_template.get_referenced_root_fields()
            if failed_dependencies := referenced_attributes & failed_attributes:
                log.warning(
                    "Skipping recomputation of Jinja2 attribute due to failed dependency",
                    node_kind=self._schema.kind,
                    attribute_name=target.attribute.name,
                    failed_dependencies=failed_dependencies,
                )
                failed_attributes.add(target.attribute.name)
                continue

            if self._has_pending_pool_dependency(schema_branch=schema_branch, jinja_template=jinja_template):
                continue

            variables = await self._resolve_jinja2_variables(
                db=db, schema_branch=schema_branch, jinja_template=jinja_template
            )

            try:
                new_value = await jinja_template.render(variables=variables)
            except JinjaTemplateError:
                log.warning(
                    "Failed to recompute Jinja2 attribute",
                    node_kind=self._schema.kind,
                    attribute_name=target.attribute.name,
                    exc_info=True,
                )
                failed_attributes.add(target.attribute.name)
                continue

            attr = self.get_attribute(name=target.attribute.name)
            if attr.value != new_value:
                try:
                    attr.validate(value=new_value, name=attr.name, schema=attr.schema)
                except ValidationError:
                    log.warning(
                        "Recomputed Jinja2 attribute failed validation",
                        node_kind=self._schema.kind,
                        attribute_name=target.attribute.name,
                        exc_info=True,
                    )
                    failed_attributes.add(target.attribute.name)
                    continue
                attr.value = new_value
                updated_attribute = await attr.save(db=db, user_id=user_id, at=update_at)
                if updated_attribute:
                    node_changelog.add_attribute(attribute=updated_attribute)

    async def _recompute_hfid(
        self,
        db: InfrahubDatabase,
        fields: set[str] | None,
        node_changelog: NodeChangelog,
        update_at: Timestamp,
        user_id: str,
    ) -> None:
        """Recompute the human-friendly ID if one of its variables was updated."""
        if not self._human_friendly_id:
            return
        if not ((fields and "human_friendly_id" in fields) or self._human_friendly_id.needs_update(fields=fields)):
            return

        await self._human_friendly_id.compute(db=db, node=self)
        updated_attribute = await self._human_friendly_id.get_node_attribute(node=self, at=update_at).save(
            at=update_at, db=db, user_id=user_id
        )
        if updated_attribute:
            node_changelog.add_attribute(attribute=updated_attribute)

    async def _recompute_display_label(
        self,
        db: InfrahubDatabase,
        fields: set[str] | None,
        node_changelog: NodeChangelog,
        update_at: Timestamp,
        user_id: str,
    ) -> None:
        """Recompute the display label if one of its variables was updated."""
        if not self._display_label:
            return
        if not ((fields and "display_label" in fields) or self._display_label.needs_update(fields=fields)):
            return

        await self._display_label.compute(db=db, node=self)
        self._display_label.get_node_attribute(node=self, at=update_at).get_create_data(node_schema=self._schema)
        updated_attribute = await self._display_label.get_node_attribute(node=self, at=update_at).save(
            at=update_at, db=db, user_id=user_id
        )
        if updated_attribute:
            node_changelog.add_attribute(attribute=updated_attribute)

    async def _generate_relationship_default(
        self,
        name: str,  # noqa: ARG002
        schema: RelationshipSchema,
        data: Any,
        db: InfrahubDatabase,
    ) -> RelationshipManager:
        return await RelationshipManager.init(
            db=db,
            data=data,
            schema=schema,
            branch=self._branch,
            at=self._at,
            node=self,
        )

    async def _generate_attribute_default(
        self,
        name: str,
        schema: AttributeSchema,
        data: Any,
        db: InfrahubDatabase,  # noqa: ARG002
    ) -> BaseAttribute:
        attr_class = ATTRIBUTE_TYPES[schema.kind].get_infrahub_class()
        attr = attr_class(
            data=data,
            name=name,
            schema=schema,
            branch=self._branch,
            at=self._at,
            node=self,
            source=self._source,
            owner=self._owner,
        )
        if isinstance(data, dict):
            attr._set_created_at(data.pop("created_at", None))
            attr._set_created_by(data.pop("created_by", None))
            attr._set_updated_at(data.pop("updated_at", None))
            attr._set_updated_by(data.pop("updated_by", None))

        return attr

    async def process_label(self, db: InfrahubDatabase | None = None) -> None:  # noqa: ARG002
        # If there label and name are both defined for this node
        #  if label is not define, we'll automatically populate it with a human friendy vesion of name
        if (
            not self._existing
            and hasattr(self, "label")
            and hasattr(self, "name")
            and self.label.value is None
            and self.name.value
        ):
            self.label.value = " ".join([word.title() for word in self.name.value.split("_")])
            self.label.is_default = False

    async def new(self, db: InfrahubDatabase, id: str | None = None, process_pools: bool = True, **kwargs: Any) -> Self:
        # Callers that create nodes outside the mutation entry points rely on the components being built here.
        profile_data_reader = ProfileDataReader(db=db, branch=self.get_branch())
        return await self.new_from_fields(
            db=db,
            fields={"id": id, **kwargs},
            pool_applier=build_attribute_pool_applier(
                profiles_applier=NodeProfilesApplier(
                    db=db, branch=self.get_branch(), profile_data_reader=profile_data_reader
                ),
                db=db,
                schema_branch=db.schema.get_schema_branch(name=self.get_branch().name),
            ),
            profiles_mandatory_field_getter=ProfilesMandatoryFieldGetter(
                db=db, branch=self.get_branch(), profile_data_reader=profile_data_reader
            ),
            process_pools=process_pools,
        )

    async def new_from_fields(
        self,
        db: InfrahubDatabase,
        fields: dict[str, Any],
        pool_applier: AttributePoolApplierInterface,
        profiles_mandatory_field_getter: ProfilesMandatoryFieldGetter,
        process_pools: bool = True,
        user_id: str = SYSTEM_USER_ID,
        generated_id: str | None = None,
    ) -> Self:
        """Initialize the node from field values keyed by name, where an `id` key, when set, is the node's uuid.

        Keeping the field values in a dict lets a schema name a field like any parameter of this method.
        Without an `id` key the node takes `generated_id`, a uuid the caller generated for it, which is not
        checked against the database; without either, the node generates its uuid. `generated_id` is a parameter
        and never a key of `fields`, so that no payload can set a uuid that is not checked.

        Raises:
            ValidationError: When the `id` is not a valid UUID or is already in use.

        """
        field_values = dict(fields)
        node_id = field_values.pop("id", None)
        if node_id and not is_valid_uuid(node_id):
            raise ValidationError({"id": f"{node_id} is not a valid UUID"})
        if node_id:
            query = await NodeCheckIDQuery.init(db=db, node_id=node_id)
            if await query.count(db=db):
                raise ValidationError({"id": f"{node_id} is already in use"})

        self.id = node_id or generated_id or str(UUIDT())

        await self._process_fields(
            db=db,
            fields=field_values,
            pool_applier=pool_applier,
            profiles_mandatory_field_getter=profiles_mandatory_field_getter,
            process_pools=process_pools,
            user_id=user_id,
        )
        await self._process_macros(db=db)

        return self

    @staticmethod
    def _merge_relationship_fields(
        definitions: Sequence[HasRelationshipFields],
    ) -> dict[str, set[str]]:
        """Merge ``relationship_fields`` from the given definitions into a single mapping."""
        extra_filters: dict[str, set[str]] = {}
        for definition in definitions:
            for rel_name, attrs in definition.relationship_fields.items():
                extra_filters.setdefault(rel_name, set()).update(attrs)
        return extra_filters

    def _collect_extra_filters(self, schema_branch: SchemaBranch) -> dict[str, set[str]]:
        """Collect peer attributes that must be loaded during relationship resolution."""
        definitions: list[HasRelationshipFields] = []

        # If we are creating a new node, we need to resolve extra filters from Display Labels or HFIDs, if we don't do
        # this the fields might be blank.
        # We could also need it when we need to recompute the Display Labels or HFIDs
        if ((not self._existing) or self._human_friendly_id) and (
            hfid := schema_branch.hfids.get_template_nodes().get(self._schema.kind)
        ):
            definitions.append(hfid)
        if ((not self._existing) or self._display_label) and (
            display_labels := schema_branch.display_labels.get_template_nodes().get(self._schema.kind)
        ):
            definitions.append(display_labels)

        # For existing nodes (updates), also include peer attributes needed by Jinja2 computed attribute templates
        if self._existing and (
            computed := schema_branch.computed_attributes.get_registered_jinja2_node(self._schema.kind)
        ):
            definitions.append(computed)

        return self._merge_relationship_fields(definitions)

    async def resolve_relationships(self, db: InfrahubDatabase, user_id: str = SYSTEM_USER_ID) -> None:
        schema_branch = db.schema.get_schema_branch(name=self.get_branch_based_on_support_type().name)
        extra_filters = self._collect_extra_filters(schema_branch=schema_branch)

        for name in self._relationships:
            relm: RelationshipManager = getattr(self, name)
            query_filter = []
            if name in extra_filters:
                query_filter.extend(list(extra_filters[name]))

            await relm.resolve(db=db, fields=query_filter, user_id=user_id)

    async def read_peers_not_in_hand(self, db: InfrahubDatabase, relationship_names: Sequence[str]) -> None:
        """Read the peers the named relationships hold only the id of, and hand each its node.

        The constraint checks, the labels computed from a peer and the write of the relationships all need
        the peer; reading them together is what spares one read of each peer per consumer. A peer is read
        as of the time its relationship carries, which is the state the relationship would read on its own,
        so relationships carrying different times are read apart. Branch-agnostic relationships are read
        apart too, as their peers are read on the global branch.
        """
        relationships_by_read: dict[tuple[Timestamp, bool], list[Relationship]] = {}
        for name in relationship_names:
            if name not in self._relationships:
                continue
            relm: RelationshipManager = getattr(self, name)
            branch_agnostic = relm.schema.branch is BranchSupportType.AGNOSTIC
            for rel in relm.relationships_holding_only_a_peer_id():
                relationships_by_read.setdefault((rel.at, branch_agnostic), []).append(rel)

        for (at, branch_agnostic), relationships in relationships_by_read.items():
            peers = await registry.manager.get_many(
                db=db,
                ids=list({rel.get_peer_id() for rel in relationships}),
                branch=self._branch,
                at=at,
                branch_agnostic=branch_agnostic,
                include_metadata=MetadataOptions.LINKED_NODES,
            )
            for rel in relationships:
                if rel.peer_id in peers:
                    rel.set_peer(value=peers[rel.peer_id])

    async def load(
        self,
        db: InfrahubDatabase,
        id: str | None = None,
        db_id: str | None = None,
        **kwargs: Any,
    ) -> Self:
        self.id = id
        self.db_id = db_id
        self._existing = True

        if not self._schema.is_schema_node:
            if hfid := kwargs.pop("human_friendly_id", None):
                self._human_friendly_id = HumanFriendlyIdentifier(
                    node_schema=self._schema, template=self._schema.human_friendly_id, value=hfid
                )
            if display_label := kwargs.pop("display_label", None):
                self._display_label = DisplayLabel(
                    node_schema=self._schema, template=self._schema.display_label, value=display_label
                )

        await self._process_fields(
            db=db, fields=kwargs, pool_applier=LoadedNodePoolApplier(), profiles_mandatory_field_getter=None
        )
        return self

    async def _create(self, db: InfrahubDatabase, user_id: str, at: Timestamp | None = None) -> NodeChangelog:
        create_at = Timestamp(at)
        self._set_created_at(create_at)
        self._set_created_by(user_id)
        self._set_updated_at(create_at)
        self._set_updated_by(user_id)

        if not self._schema.is_schema_node:
            await self.add_human_friendly_id(db=db)
            await self.add_display_label(db=db)

        await self._check_property_owner_kinds(db=db)
        # The default branch does not see a new branch-aware node, so only a branch-agnostic one can show its sources.
        if self.get_branch_based_on_support_type().is_global:
            await self._check_shared_sources(
                db=db, attributes=[self.get_attribute(name=name) for name in self._attributes]
            )
        query = await NodeCreateAllQuery.init(db=db, node=self, at=create_at, user_id=user_id)
        await query.execute(db=db)

        _, self.db_id = query.get_self_ids()
        self._at = create_at
        self._existing = True

        new_ids = query.get_ids()
        node_changelog = NodeChangelog(node_id=self.get_id(), node_kind=self.get_kind(), display_label="")

        if self._human_friendly_id:
            node_changelog.create_attribute(
                attribute=self._human_friendly_id.get_node_attribute(node=self, at=create_at)
            )
        if self._display_label:
            node_changelog.create_attribute(attribute=self._display_label.get_node_attribute(node=self, at=create_at))

        # Go over the list of Attribute and assign the new IDs one by one
        for name in self._attributes:
            attr: BaseAttribute = getattr(self, name)
            attr.id, attr.db_id = new_ids[name]
            attr.at = create_at
            attr._set_created_at(create_at)
            attr._set_created_by(user_id)
            attr._set_updated_at(create_at)
            attr._set_updated_by(user_id)
            node_changelog.create_attribute(attribute=attr)

        # Go over the list of relationships and assign the new IDs one by one
        for name in self._relationships:
            relm: RelationshipManager = getattr(self, name)
            for rel in relm._relationships:
                identifier = f"{rel.schema.identifier}::{rel.peer_id}"
                rel.id, rel.db_id = new_ids[identifier]
                node_changelog.create_relationship(relationship=rel)

        await self._set_changelog_labels(db=db, node_changelog=node_changelog)
        return node_changelog

    async def _check_property_owner_kinds(self, db: InfrahubDatabase) -> None:
        """Refuse the create when an attribute has an owner that is not an account or an account group.

        Raises:
            ValidationError: When an owner is not found, or is not an account or an account group.

        """
        owner_ids = {
            _owner_path(name): [str(attr.owner_id)]
            for name in self._attributes
            if (attr := self.get_attribute(name=name)).owner_id
        }
        await check_field_owner_kinds(
            lookup=OwnershipRepository(db=db, branch=self._branch, at=None), owner_ids=owner_ids
        )

    async def _check_changed_owners_and_sources(
        self, db: InfrahubDatabase, at: Timestamp, fields: list[str] | None
    ) -> None:
        """Refuse the update before any write when it gives an attribute a refused owner or an inactive source.

        An owner or a source that the database already holds is not checked again, so a node that was deleted later
        does not stop the update.

        Raises:
            ValidationError: When a new owner or a new source is not found, or a new owner is not an account or an
                account group.

        """
        owner_ids: dict[str, list[str]] = {}
        source_ids: dict[str, list[str]] = {}
        changed_source_attributes: list[BaseAttribute] = []
        attributes = [
            attr
            for name in self._attributes
            if (not fields or name in fields)
            and (attr := self.get_attribute(name=name)).id
            and (attr.owner_id or attr.source_id)
        ]
        if attributes:
            query = await NodeListGetAttributeQuery.init(
                db=db,
                ids=[self.get_id()],
                fields={attr.name: True for attr in attributes},
                branch=self._branch,
                at=at,
                include_metadata=MetadataOptions.LINKED_NODES,
            )
            await query.execute(db=db)
            for attr in attributes:
                stored_attr, _ = query.get_result_by_id_and_name(self.get_id(), attr.name)
                stored_owner = stored_attr.node_properties.get(NodeProperty.OWNER.value)
                if attr.owner_id and (stored_owner is None or stored_owner.uuid != str(attr.owner_id)):
                    owner_ids[_owner_path(attr.name)] = [str(attr.owner_id)]
                stored_source = stored_attr.node_properties.get(NodeProperty.SOURCE.value)
                if attr.source_id and (stored_source is None or stored_source.uuid != str(attr.source_id)):
                    path = f"{attr.name}.{NodeProperty.SOURCE.value}"
                    source_ids[path] = [str(attr.source_id)]
                    changed_source_attributes.append(attr)
        lookup = OwnershipRepository(db=db, branch=self._branch, at=None)
        await check_field_owner_kinds(lookup=lookup, owner_ids=owner_ids)
        await check_field_owner_kinds(lookup=lookup, owner_ids=source_ids, rule=SOURCE_RULE)
        await self._check_shared_sources(db=db, attributes=changed_source_attributes)

    async def _check_shared_sources(self, db: InfrahubDatabase, attributes: list[BaseAttribute]) -> None:
        """Refuse a source of a branch-agnostic attribute that the default branch does not hold.

        Raises:
            ValidationError: When the default branch does not hold the source, or the profile that gives the value.

        """
        if self._branch.is_default:
            return
        source_ids: dict[str, list[str]] = {}
        profile_ids: dict[str, list[str]] = {}
        for attr in attributes:
            if attr.source_id and attr.get_branch_based_on_support_type().is_global:
                ids = profile_ids if attr.is_from_profile else source_ids
                ids[f"{attr.name}.{NodeProperty.SOURCE.value}"] = [str(attr.source_id)]
        # A source on the global branch is visible on all branches, so the default branch must hold it.
        lookup = OwnershipRepository(db=db, branch=registry.get_branch_from_registry(), at=None)
        await check_field_owner_kinds(lookup=lookup, owner_ids=source_ids, rule=SOURCE_RULE.on_default_branch())
        await check_field_owner_kinds(
            lookup=lookup, owner_ids=profile_ids, rule=PROFILE_SOURCE_RULE.on_default_branch()
        )

    async def _set_changelog_labels(self, db: InfrahubDatabase, node_changelog: NodeChangelog) -> None:
        """Fill the changelog with this node's display label and the HFID it holds.

        The HFID is never computed here, since a node loaded with only some of its fields would compute
        it from values it does not hold; an HFID the node does not hold is left unset for the event
        enrichment to read from storage.
        """
        node_changelog.hfid = self.get_materialized_hfid()
        node_changelog.display_label = await self.get_display_label(db=db)

    async def _update(
        self, db: InfrahubDatabase, user_id: str, at: Timestamp | None = None, fields: list[str] | None = None
    ) -> NodeChangelog:
        """Update the node in the database if needed."""
        update_at = Timestamp(at)
        node_changelog = NodeChangelog(node_id=self.get_id(), node_kind=self.get_kind(), display_label="")
        await self._check_changed_owners_and_sources(db=db, at=update_at, fields=fields)

        # Go over the list of Attribute and update them one by one
        for name in self._attributes:
            if (fields and name in fields) or not fields:
                attr = self.get_attribute(name=name)
                updated_attribute = await attr.save(db=db, user_id=user_id, at=update_at)
                if updated_attribute:
                    node_changelog.add_attribute(attribute=updated_attribute)

        # Go over the list of relationships and update them one by one
        processed_relationships: list[str] = []
        for name in self._relationships:
            if (fields and name in fields) or not fields:
                processed_relationships.append(name)
                rel = self.get_relationship(name=name)
                updated_relationship = await rel.save(db=db, user_id=user_id, at=update_at)
                node_changelog.add_relationship(relationship_changelog=updated_relationship)

        # Recompute Jinja2 computed attributes affected by the updated fields
        await self._recompute_local_jinja2(
            db=db, fields=fields, node_changelog=node_changelog, update_at=update_at, user_id=user_id
        )
        updated_fields: set[str] | None = None
        if fields is not None:
            updated_fields = set(fields) | set(node_changelog.updated_fields)
        # Recompute the human-friendly ID if one of its variables was updated
        await self._recompute_hfid(
            db=db, fields=updated_fields, node_changelog=node_changelog, update_at=update_at, user_id=user_id
        )
        # Recompute the display label if one of its variables was updated
        await self._recompute_display_label(
            db=db, fields=updated_fields, node_changelog=node_changelog, update_at=update_at, user_id=user_id
        )

        await self._set_changelog_labels(db=db, node_changelog=node_changelog)

        if node_changelog.has_changes:
            await self._add_parent_to_changelog(
                db=db, node_changelog=node_changelog, processed_relationships=processed_relationships
            )
            self._set_updated_at(update_at)
            self._set_updated_by(user_id)
            update_branch = self.get_branch_based_on_support_type()
            if update_branch.is_default or update_branch.is_global:
                await self._save_metadata(db=db, branch=update_branch)
        return node_changelog

    async def _add_parent_to_changelog(
        self, db: InfrahubDatabase, node_changelog: NodeChangelog, processed_relationships: list[str]
    ) -> None:
        """Report the node's parent when the update did not go through the parent relationship itself."""
        parent_relationship = self._get_parent_relationship_name()
        if not parent_relationship or parent_relationship in processed_relationships:
            return

        relationship_manager = self.get_relationship(name=parent_relationship)
        if parent := await relationship_manager.get_parent(db=db):
            node_changelog.add_parent_from_relationship(parent=parent)

    async def add_changelog_attribute(
        self, db: InfrahubDatabase, attribute: AttributeChangelog, keep_unchanged: bool = False
    ) -> None:
        """Add a change that the last save did not write to the changelog of that save.

        Args:
            db: The database handle that reads the parent of the node.
            attribute: The change to add.
            keep_unchanged: True to add the change also when its value stays the same.

        Raises:
            InitializationError: When the node has not been saved.

        """
        node_changelog = self.node_changelog
        node_changelog.add_attribute(attribute=attribute, keep_unchanged=keep_unchanged)
        if node_changelog.has_changes and not node_changelog.parent:
            await self._add_parent_to_changelog(db=db, node_changelog=node_changelog, processed_relationships=[])

    async def save(
        self,
        db: InfrahubDatabase,
        user_id: str = SYSTEM_USER_ID,
        at: Timestamp | None = None,
        fields: list[str] | None = None,
    ) -> Self:
        """Create or Update the Node in the database."""
        save_at = Timestamp(at)

        if self._existing:
            self._node_changelog = await self._update(db=db, user_id=user_id, at=save_at, fields=fields)
        else:
            self._node_changelog = await self._create(db=db, user_id=user_id, at=save_at)

        return self

    async def _save_metadata(self, db: InfrahubDatabase, branch: Branch) -> None:
        if user_id := self._get_updated_by():
            update_metadata_query = await NodeUpdateMetadataQuery.init(
                db=db, branch=branch, node_id=self.get_id(), user_id=user_id, at=self._get_updated_at()
            )
            await update_metadata_query.execute(db=db)

    async def delete(self, db: InfrahubDatabase, user_id: str = SYSTEM_USER_ID, at: Timestamp | None = None) -> None:
        """Delete the Node in the database."""
        delete_at = Timestamp(at)

        node_changelog = NodeChangelog(node_id=self.get_id(), node_kind=self.get_kind(), display_label="")
        await self._set_changelog_labels(db=db, node_changelog=node_changelog)
        # Go over the list of Attribute and update them one by one
        for name in self._attributes:
            attr: BaseAttribute = getattr(self, name)
            if deleted_attribute := await attr.delete(db=db, at=delete_at, user_id=user_id):
                node_changelog.add_attribute(attribute=deleted_attribute)

        if self._human_friendly_id:
            deleted_attribute = await self._human_friendly_id.get_node_attribute(node=self, at=delete_at).delete(
                db=db,
                user_id=user_id,
                at=delete_at,
            )
            if deleted_attribute:
                node_changelog.add_attribute(attribute=deleted_attribute)

        if self._display_label:
            deleted_attribute = await self._display_label.get_node_attribute(node=self, at=delete_at).delete(
                db=db, at=delete_at, user_id=user_id
            )
            if deleted_attribute:
                node_changelog.add_attribute(attribute=deleted_attribute)

        branch = self.get_branch_based_on_support_type()

        delete_query = await RelationshipDeleteAllQuery.init(
            db=db,
            node_id=self.get_id(),
            branch=branch,
            user_id=user_id,
            at=delete_at,
            branch_agnostic=branch.name == GLOBAL_BRANCH_NAME,
        )
        await delete_query.execute(db=db)

        deleted_relationships_changelogs = delete_query.get_deleted_relationships_changelog(self._schema)
        for relationship_changelog in deleted_relationships_changelogs:
            node_changelog.add_relationship(relationship_changelog=relationship_changelog)

        await OwnershipRepository(db=db, branch=self._branch, at=None).close_node_owner_edges(
            node_id=self.get_id(), write_branch=branch, at=delete_at, user_id=user_id
        )

        query = await NodeDeleteQuery.init(db=db, node=self, at=delete_at, user_id=user_id)
        await query.execute(db=db)

        retirement_query = await RetireNodeAgnosticFieldsQuery.init(
            db=db, node_uuids=[self.get_id()], at=delete_at, user_id=user_id
        )
        await retirement_query.execute(db=db)
        retired = retirement_query.get_data()
        if retired.edges_closed:
            log.debug(
                "Retired branch-agnostic fields of a deleted node",
                node_id=self.get_id(),
                node_kind=self.get_kind(),
                edges_closed=retired.edges_closed,
                at=delete_at.to_string(),
            )

        self._node_changelog = node_changelog

    async def to_graphql(
        self,
        db: InfrahubDatabase,
        fields: dict | None = None,
        related_node_ids: set | None = None,
        filter_sensitive: bool = False,
        permissions: dict | None = None,
        include_properties: bool = True,
    ) -> dict:
        """Generate GraphQL Payload for all attributes.

        Returns:
            (dict): Return GraphQL Payload

        """
        response: dict[str, Any] = {"id": self.id, KIND_GRAPHQL_FIELD_NAME: self.get_kind()}

        if related_node_ids is not None:
            related_node_ids.add(self.id)

        FIELD_NAME_TO_EXCLUDE = ["id"] + self._schema.relationship_names

        field_names = (
            [field_name for field_name in fields if field_name not in FIELD_NAME_TO_EXCLUDE]
            if fields and isinstance(fields, dict)
            else self._schema.attribute_names + ["__typename", "display_label"]
        )

        for field_name in field_names:
            if field_name == "__typename":
                # Note we already store kind within KIND_GRAPHQL_FIELD_NAME.
                response[field_name] = self.get_kind()
                continue

            if field_name == "display_label":
                response[field_name] = await self.get_display_label(db=db)
                continue

            if field_name == "hfid":
                response[field_name] = await self.get_hfid(db=db)
                continue

            field: BaseAttribute | None = getattr(self, field_name, None)

            if not field:
                response[field_name] = None
                continue

            if fields and isinstance(fields, dict):
                response[field_name] = await field.to_graphql(
                    db=db,
                    fields=fields.get(field_name),
                    related_node_ids=related_node_ids,
                    filter_sensitive=filter_sensitive,
                    permissions=permissions,
                    include_properties=include_properties,
                )
            else:
                response[field_name] = await field.to_graphql(
                    db=db,
                    filter_sensitive=filter_sensitive,
                    permissions=permissions,
                    include_properties=include_properties,
                )

        for relationship_schema in self.get_schema().relationships:
            peer_rels = []
            if not fields or relationship_schema.name not in fields:
                continue
            rel_manager = getattr(self, relationship_schema.name, None)
            if rel_manager is None:
                continue
            try:
                if relationship_schema.cardinality is RelationshipCardinality.ONE:
                    rel = rel_manager.get_one()
                    if rel:
                        peer_rels = [rel]
                else:
                    peer_rels = list(rel_manager)
                if peer_rels:
                    response[relationship_schema.name] = [
                        {"node": _build_peer_stub(relationship=relationship)}
                        for relationship in peer_rels
                        if relationship.peer_id
                    ]
            except LookupError:
                continue

        return response

    async def _build_meta_response(self, field_name: str, fields: dict) -> dict:
        data = {}
        for meta_field in fields.get(field_name, {}):
            if meta_field == "created_at":
                created_at = self._get_created_at()
                data["created_at"] = created_at.to_datetime() if created_at else None

            if meta_field == "created_by":
                data["created_by"] = (
                    {"id": self._get_created_by(), "__kind__": "CoreAccount"} if self._get_created_by() else None
                )

            if meta_field == "updated_by":
                data["updated_by"] = (
                    {"id": self._get_updated_by(), "__kind__": "CoreAccount"} if self._get_updated_by() else None
                )

            if meta_field == "updated_at":
                updated_at = self._get_updated_at()
                data["updated_at"] = updated_at.to_datetime() if updated_at else None

            if meta_field in {"ownership", "sources"}:
                data[meta_field] = {"node_id": self.get_id()}

            if meta_field == "permissions":
                data[meta_field] = {"node_id": self.get_id(), "kind": self.get_kind()}

            if not (self.get_schema().is_profile_schema or self.get_schema().is_template_schema):
                continue
            if meta_field in {"target_ownership", "target_field_ownership", "target_field_sources"}:
                # The nodes of a profile or an object template are of the kind that its schema names.
                data[meta_field] = {"node_id": self.get_id(), "target_kind": self.get_schema().name}
            if meta_field == "target_sources":
                data[meta_field] = {"node_id": self.get_id(), "holder": NODE_TARGET_SOURCES_HOLDER}
        return data

    async def from_graphql(
        self,
        data: dict,
        db: InfrahubDatabase,
        pool_applier: AttributePoolApplierInterface,
        process_pools: bool = True,
        user_id: str = SYSTEM_USER_ID,
    ) -> bool:
        """Update object from a GraphQL payload, drawing from or releasing to number pools as `user_id`.

        The pools are applied once every key of the payload is applied, since the division of a scoped pool is read
        from the node's other fields; without `process_pools` nothing is drawn: each pool is resolved, and the key of
        the node's division of a scoped pool is stored beside the pool id. With `process_pools`, a number changed or
        reset to its default without naming a pool is checked against the pool tracking it, unless the node is a
        resource pool, whose numbers no pool tracks.
        """
        changed = False
        pooled_attributes: list[BaseAttribute] = []
        changed_numbers: list[BaseAttribute] = []
        reset_numbers: list[BaseAttribute] = []

        for key, value in data.items():
            if key in self._attributes and isinstance(value, dict):
                attribute: BaseAttribute = getattr(self, key)
                held_value = attribute.value
                changed |= await attribute.from_graphql(data=value)
                if _requests_pool(value):
                    pooled_attributes.append(attribute)
                elif _changes_a_tracked_number(attribute=attribute, value=value, held_value=held_value):
                    changed_numbers.append(attribute)
                elif _resets_a_tracked_number(attribute=attribute, value=value):
                    reset_numbers.append(attribute)

            if key in self._relationships:
                rel: RelationshipManager = getattr(self, key)
                changed |= await rel.update(db=db, data=value, process_delete=process_pools)

        for attribute in pooled_attributes:
            await pool_applier.apply(node=self, attribute=attribute, allocate=process_pools, user_id=user_id)

        if process_pools and not is_resource_pool_schema(schema=self.get_schema()):
            for attribute in changed_numbers:
                await pool_applier.check_value_change(node=self, attribute=attribute)
            for attribute in reset_numbers:
                await pool_applier.check_reset_to_default(node=self, attribute=attribute)

        return changed

    async def set_human_friendly_id(self, value: list[str] | None) -> None:
        """Set the human friendly ID of this node if one is set. `save()` must be called to commit the change in the database."""
        if self._human_friendly_id is None:
            return

        self._human_friendly_id.set_value(value=value, manually_assigned=True)

    async def set_display_label(self, value: str | None) -> None:
        """Set the display label of this node if one is set. `save()` must be called to commit the change in the database."""
        if self._display_label is None:
            return

        self._display_label.set_value(value=value, manually_assigned=True)

    def _get_parent_relationship_name(self) -> str | None:
        """Return the name of the parent relationship is one is present."""
        for relationship in self._schema.relationships:
            if relationship.kind == RelationshipKind.PARENT:
                return relationship.name

        return None

    def get_relationships(
        self, kind: RelationshipKind, exclude: Sequence[str] | None = None
    ) -> list[RelationshipSchema]:
        """Return relationships of a given kind with the possibility to exclude some of them by name."""
        if exclude is None:
            exclude = []

        return [
            relationship
            for relationship in self.get_schema().relationships
            if relationship.name not in exclude and relationship.kind == kind
        ]

    def validate_relationships(self) -> None:
        for name in self._relationships:
            relm: RelationshipManager = getattr(self, name)
            relm.validate()

    async def get_parent_relationship_peer(self, db: InfrahubDatabase, name: str) -> Node | None:
        """When a node has a parent relationship of a given name, this method returns the peer of that relationship.

        Raises:
            ValueError: When the relationship is not of kind 'parent'.

        """
        relationship = self.get_schema().get_relationship(name=name)
        if relationship.kind != RelationshipKind.PARENT:
            raise ValueError(f"Relationship '{name}' is not of kind 'parent'")

        relm: RelationshipManager = getattr(self, name)
        return await relm.get_peer(db=db)

from __future__ import annotations

import ipaddress
import re
from enum import Enum
from typing import TYPE_CHECKING, Any

import netaddr
import ujson
from infrahub_sdk.exceptions import TimestampFormatError
from infrahub_sdk.utils import is_valid_url
from infrahub_sdk.uuidt import UUIDT
from pydantic import BaseModel, Field

from infrahub import config
from infrahub.constants.database import MAX_SUPPORTED_INTEGER, MIN_SUPPORTED_INTEGER
from infrahub.core import registry
from infrahub.core.changelog.models import AttributeChangelog
from infrahub.core.constants import (
    NULL_VALUE,
    POOL_TRACKED_ATTRIBUTE_KINDS,
    SYSTEM_USER_ID,
    AttributeDBNodeType,
    BranchSupportType,
    InfrahubKind,
    MetadataOptions,
    PoolRecordProvenance,
)
from infrahub.core.constants.schema import NodeProperty
from infrahub.core.graph.schema import get_attribute_value_key
from infrahub.core.metadata.interface import MetadataInterface
from infrahub.core.metadata.model import MetadataInfo
from infrahub.core.ownership.fields import attribute_owners_change
from infrahub.core.ownership.input import OWNER_RULE, OWNERS_KEY, SOURCE_RULE, SOURCES_KEY, check_owner_kinds
from infrahub.core.ownership.models import HolderKey, HolderList, HolderVertex, StoredOwnerState
from infrahub.core.ownership.repository import OwnershipRepository
from infrahub.core.property import FlagPropertyMixin, NodePropertyData, NodePropertyMixin
from infrahub.core.query.attribute import AttributeDeleteQuery, AttributeUpdateFlagQuery, AttributeUpdateValueQuery
from infrahub.core.query.node import AttributeFromDB, NodeListGetAttributeQuery
from infrahub.core.timestamp import Timestamp
from infrahub.core.utils import convert_ip_to_binary_str
from infrahub.exceptions import ValidationError
from infrahub.helpers import hash_password
from infrahub.log import get_logger

from ..types import is_large_attribute_type
from .constants.relationship_label import RELATIONSHIP_TO_NODE_LABEL, RELATIONSHIP_TO_VALUE_LABEL
from .schema.attribute_parameters import NumberAttributeParameters

if TYPE_CHECKING:
    from infrahub.core.branch import Branch
    from infrahub.core.node import Node
    from infrahub.core.query.resource_manager import TrackingPool
    from infrahub.core.schema import AttributeSchema, MainSchemaTypes
    from infrahub.database import InfrahubDatabase


log = get_logger()

# Use a more user-friendly threshold than Neo4j one (8167 bytes).
MAX_STRING_LENGTH = 4096
LIST_INPUT_KEYS = {NodeProperty.OWNER.value: OWNERS_KEY, NodeProperty.SOURCE.value: SOURCES_KEY}
"""The key of the list that an attribute input gives in place of each deprecated single property."""


def gives_only_owners_or_sources(value: Any) -> bool:
    """Whether an attribute input gives `owners`, `sources` or both, and nothing else.

    Only such an input leaves its value to a profile, an object template or the pool of a template.
    """
    return isinstance(value, dict) and bool(value) and value.keys() <= {OWNERS_KEY, SOURCES_KEY}


def validate_string_length(value: str | None) -> None:
    """Validates input string length does not exceed a given threshold.

    Neo4J cannot index string values larger than 8167 bytes,
    see https://neo4j.com/developer/kb/index-limitations-and-workaround/.

    Note `value` parameter is optional as this function could be called from an attribute class
    with optional value such as StringOptional.

    Raises:
        ValidationError: When the string length exceeds the maximum allowed value.

    """
    if value is None:
        return

    if 3 + len(value.encode("utf-8")) >= MAX_STRING_LENGTH:
        raise ValidationError(f"Text attribute length should be less than {MAX_STRING_LENGTH} characters.")


class PayloadPresence(Enum):
    """Whether a payload field was left out, sent as an explicit null, or sent with a value."""

    ABSENT = "absent"
    NULL = "null"
    SET = "set"

    @classmethod
    def of(cls, data: dict, key: str) -> PayloadPresence:
        if key not in data:
            return cls.ABSENT
        return cls.NULL if data[key] is None else cls.SET


class PoolPropertyData(NodePropertyData):
    allocated_value: int | None
    """The number the pool allocated to the attribute, None when a user provided the value."""


class TrackingPoolNotLoaded(Enum):
    """Marks an attribute read without trying to load its pool versus read and has no active pool."""

    NOT_LOADED = "not_loaded"


class AttributeCreateData(BaseModel):
    uuid: str
    name: str
    type: str
    branch: str
    branch_level: int
    branch_support: str
    status: str
    content: dict[str, Any]
    is_default: bool
    is_protected: bool
    source_prop: list[NodePropertyData] = Field(default_factory=list)
    owner_prop: list[NodePropertyData] = Field(default_factory=list)
    pool_prop: list[PoolPropertyData] = Field(default_factory=list)


class BaseAttribute(FlagPropertyMixin, NodePropertyMixin, MetadataInterface):
    type: type | tuple[type] | None = None

    _rel_to_node_label: str = RELATIONSHIP_TO_NODE_LABEL
    _rel_to_value_label: str = RELATIONSHIP_TO_VALUE_LABEL

    def __init__(
        self,
        name: str,
        schema: AttributeSchema,
        branch: Branch,
        at: Timestamp,
        node: Node,
        id: str | None = None,
        db_id: str | None = None,
        data: dict | str | AttributeFromDB | None = None,
        is_default: bool = False,
        is_from_profile: bool = False,
        **kwargs: Any,
    ) -> None:
        self.id = id
        self.db_id = db_id

        self.name = name
        self.node = node
        self.schema = schema
        self.branch = branch
        self.at = at
        self.is_default = is_default
        self.is_from_profile = is_from_profile
        self.from_pool: dict | None = None
        self.value_presence = PayloadPresence.ABSENT
        self.from_pool_presence = PayloadPresence.ABSENT
        self.is_default_presence = PayloadPresence.ABSENT
        self._tracking_pool: TrackingPool | TrackingPoolNotLoaded | None = TrackingPoolNotLoaded.NOT_LOADED

        self._init_node_property_mixin(kwargs)
        self._init_flag_property_mixin(kwargs)

        self._metadata = MetadataInfo(
            created_at=kwargs.get("created_at"),
            created_by=kwargs.get("created_by"),
            updated_at=kwargs.get("updated_at"),
            updated_by=kwargs.get("updated_by"),
        )

        self.value = None

        if isinstance(data, AttributeFromDB):
            self.load_from_db(data=data)

        elif isinstance(data, dict):
            self.value = data.get("value")
            self.from_pool = data.get("from_pool")
            self.value_presence = PayloadPresence.of(data=data, key="value")
            self.from_pool_presence = PayloadPresence.of(data=data, key="from_pool")

            self.is_default = data.get("is_default", self.is_default or gives_only_owners_or_sources(value=data))
            if "is_from_profile" in data:
                self.is_from_profile = data.get("is_from_profile")

            fields_to_extract_from_data = ["id"] + self._flag_properties + self._node_properties
            for field_name in fields_to_extract_from_data:
                list_key = LIST_INPUT_KEYS.get(field_name)
                if list_key is not None and list_key in data:
                    # The list of the input replaces the deprecated single property, so the list is written once.
                    continue
                setattr(self, field_name, data.get(field_name, None))

        elif data is None:
            self.is_default = True
        else:
            self.value = data
            self.value_presence = PayloadPresence.SET

        # Assign default values
        if self.value is None and self.schema.default_value is not None:
            self.value = self.schema.default_value
            self.is_default = True

        if self.value is not None:
            self.validate(value=self.value, name=self.name, schema=self.schema)
            self.value = self._normalize_value(self.value)

        if self.is_enum and self.value:
            self.value = self.schema.convert_value_to_enum(self.value)

        if self.is_protected is None:
            self.is_protected = False

    @property
    def is_enum(self) -> bool:
        return bool(self.schema.enum)

    @property
    def tracking_pool(self) -> TrackingPool | None:
        if self._tracking_pool is TrackingPoolNotLoaded.NOT_LOADED:
            return None
        return self._tracking_pool

    @tracking_pool.setter
    def tracking_pool(self, tracking_pool: TrackingPool | None) -> None:
        self._tracking_pool = tracking_pool

    @property
    def tracking_pool_known(self) -> bool:
        """Whether `tracking_pool` says which pool tracks the attribute, or that none does."""
        return self._tracking_pool is not TrackingPoolNotLoaded.NOT_LOADED

    def get_branch_based_on_support_type(self) -> Branch:
        """If the attribute is branch aware, return the Branch object associated with this attribute.

        If the attribute is branch agnostic return the Global Branch.

        Returns:
            Branch:

        """
        if self.schema.branch == BranchSupportType.AGNOSTIC:
            return registry.get_global_branch()
        return self.branch

    @classmethod
    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        registry.attribute[cls.__name__] = cls

    def get_kind(self) -> str:
        return self.schema.kind

    def get_value(self) -> Any:
        if isinstance(self.value, Enum):
            return self.value.value
        return self.value

    def get_property(self, name: str) -> Any:
        if not hasattr(self, name):
            raise ValueError(f"{name} is not a valid property of {self.name} on {self.node.get_kind()}")
        return getattr(self, name)

    def set_default_value(self) -> None:
        self.value = self.schema.default_value
        if self.is_enum and self.value:
            self.value = self.schema.convert_value_to_enum(self.value)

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

    @staticmethod
    def get_allowed_property_in_path() -> list[str]:
        return ["value"]

    @classmethod
    def validate(cls, value: Any, name: str, schema: AttributeSchema) -> bool:
        if value is None and schema.optional is False:
            raise ValidationError({name: f"A value must be provided for {name}"})
        if value is None and schema.optional is True:
            return True

        cls.validate_format(value=value, name=name, schema=schema)
        cls.validate_content(value=value, name=name, schema=schema)

        return True

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Validate the format of the attribute.

        Args:
            value (Any): value to validate
            name (str): name of the attribute to include in a potential error message
            schema (AttributeSchema): schema for this attribute

        Raises:
            ValidationError: Format of the attribute value is not valid

        """
        value_to_check = value
        if schema.enum and isinstance(value, Enum):
            value_to_check = value.value
        if not isinstance(value_to_check, cls.type):
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"})

    @classmethod
    def validate_content(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Validate the content of the attribute.

        Args:
            value (Any): value to validate
            name (str): name of the attribute to include in a potential error message
            schema (AttributeSchema): schema for this attribute

        Raises:
            ValidationError: Content of the attribute value is not valid

        """
        if regex := schema.get_regex():
            if schema.kind == "List":
                validation_values = [str(entry) for entry in value]
            else:
                validation_values = [str(value)]

            for validation_value in validation_values:
                try:
                    is_valid = re.match(pattern=regex, string=str(validation_value))
                except re.error as exc:
                    raise ValidationError({name: f"The regex defined in the schema is not valid ({regex!r})"}) from exc

                if not is_valid:
                    raise ValidationError({name: f"{validation_value} must conform with the regex: {regex!r}"})

        if (min_length := schema.get_min_length()) and len(value) < min_length:
            raise ValidationError({name: f"{value} must have a minimum length of {min_length!r}"})

        if (max_length := schema.get_max_length()) and len(value) > max_length:
            raise ValidationError({name: f"{value} must have a maximum length of {max_length!r}"})

        # Some invalid values may exist due to https://github.com/opsmill/infrahub/issues/6714.
        if config.SETTINGS.main.schema_strict_mode and isinstance(schema.parameters, NumberAttributeParameters):
            schema.parameters.check_valid_value(value=value, name=name)

        if schema.enum:
            try:
                schema.convert_value_to_enum(value)
            except ValueError as exc:
                raise ValidationError({name: f"{value} must be one of {schema.enum!r}"}) from exc

    @classmethod
    def deserialize_from_string(cls, value_as_string: str) -> Any:
        """Return a value corresponding to the attribute type given it formatted as a string."""
        return cls.type(value_as_string)

    def to_db(self) -> dict[str, Any]:
        """Return the properties of the AttributeValue node in Dict format."""
        data: dict[str, Any] = {"is_default": self.is_default}
        if self.value is None:
            data["value"] = NULL_VALUE
        else:
            serialized_value = self.serialize_value()
            if isinstance(serialized_value, str) and not is_large_attribute_type(self.schema.kind):
                # Perform validation here to avoid an extra serialization during validation step.
                # Standard non-str attributes (integer, boolean) do not exceed limit size related to neo4j indexing.
                validate_string_length(serialized_value)
            data["value"] = serialized_value

        if AttributeDBNodeType.INDEXED not in self.get_db_node_type():
            data["value_key"] = get_attribute_value_key(data["value"])

        return data

    def load_from_db(self, data: AttributeFromDB) -> None:
        self.value = self.value_from_db(data=data)
        self.is_default = data.is_default
        self.is_from_profile = data.is_from_profile
        self._tracking_pool = data.tracking_pool if data.tracking_pool_loaded else TrackingPoolNotLoaded.NOT_LOADED

        self.id = data.attr_uuid
        self.db_id = data.attr_id

        for prop_name in self._flag_properties:
            if prop_name in data.flag_properties:
                setattr(self, prop_name, data.flag_properties[prop_name])

        for prop_name in self._node_properties:
            if prop_name in data.node_properties:
                setattr(self, prop_name, data.node_properties[prop_name].uuid)

        self._set_created_at(data.created_at)
        self._set_created_by(data.created_by)
        self._set_updated_at(data.updated_at)
        self._set_updated_by(data.updated_by)

    def value_from_db(self, data: AttributeFromDB) -> Any:
        if data.value == NULL_VALUE:
            return None
        return self.deserialize_value(data=data)

    def serialize_value(self) -> Any:
        """Serialize the value before storing it in the database."""
        if isinstance(self.value, Enum):
            return self.value.value
        return self.value

    def deserialize_value(self, data: AttributeFromDB) -> Any:
        """Deserialize the value coming from the database."""
        return data.value

    @classmethod
    def _normalize_value(cls, value: Any) -> Any:
        """Return the canonical form of a value.

        Exposed on the class so that a value can be checked for canonicality without building an
        attribute instance.
        """
        return value

    async def save(
        self, db: InfrahubDatabase, user_id: str = SYSTEM_USER_ID, at: Timestamp | None = None
    ) -> AttributeChangelog | None:
        """Create or Update the Attribute in the database."""
        save_at = Timestamp(at)

        if not self.id:
            return None

        return await self._update(db=db, user_id=user_id, at=save_at)

    def get_branch_for_delete(self) -> Branch:
        """Get the appropriate branch for explicit attribute delete operations.

        For branch-agnostic attributes on branch-aware nodes, use the current branch
        to create branch-scoped deletion edges rather than global deletion.

        Returns:
            Branch: The branch to use for the delete operation

        """
        if (
            self.schema.branch == BranchSupportType.AGNOSTIC
            and self.node is not None
            and self.node._schema.branch == BranchSupportType.AWARE
        ):
            return self.branch

        return self.get_branch_based_on_support_type()

    async def delete(
        self, db: InfrahubDatabase, user_id: str = SYSTEM_USER_ID, at: Timestamp | None = None
    ) -> AttributeChangelog | None:
        if not self.db_id:
            return None

        delete_at = Timestamp(at)
        branch = self.get_branch_for_delete()

        query = await AttributeDeleteQuery.init(db=db, branch=branch, attr=self, user_id=user_id, at=delete_at)
        await query.execute(db=db)
        previous_value = query.get_previous_property_value()

        if not previous_value:
            return None

        return AttributeChangelog(
            name=self.name,
            value=None,
            value_previous=previous_value,
            kind=self.schema.kind,
        )

    async def _update(
        self, db: InfrahubDatabase, user_id: str, at: Timestamp | None = None
    ) -> AttributeChangelog | None:
        """Update the attribute in the database.

        Get the current value
         - If the value is the same, do nothing
         - If the value is different, create new node and update relationship

        """
        update_at = Timestamp(at)

        # Validate if the value is still correct, will raise a ValidationError if not
        self.validate(value=self.value, name=self.name, schema=self.schema)
        if self.value is not None:
            self.value = self._normalize_value(self.value)

        # Check if the current value is still the default one
        if self.is_default:
            default_value = self.schema.default_value
            if default_value is not None:
                default_value = self._normalize_value(default_value)
            if isinstance(self.value, Enum):
                has_default_value = default_value == self.value.value
            else:
                has_default_value = default_value == self.value
            if (self.schema.default_value is not None and not has_default_value) or (
                self.schema.default_value is None and self.value is not None
            ):
                self.is_default = False

        query = await NodeListGetAttributeQuery.init(
            db=db,
            ids=[self.node.id],
            fields={self.name: True},
            branch=self.branch,
            at=update_at,
            include_metadata=MetadataOptions.LINKED_NODES,
        )
        await query.execute(db=db)
        current_attr_data, _ = query.get_result_by_id_and_name(self.node.id, self.name)

        changelog = AttributeChangelog(
            name=self.name,
            value=self.to_db().get("value"),
            value_previous=current_attr_data.value,
            kind=self.schema.kind,
        )

        branch = self.get_branch_based_on_support_type()

        # ---------- Update the Value ----------
        # The upgrade keys the stored values only on Neo4j, so on Memgraph a value stored before it has no key.
        stored_content = {key: value for key, value in current_attr_data.content.items() if key != "value_key"}
        new_content = {key: value for key, value in self.to_db().items() if key != "value_key"}
        if stored_content != new_content:
            # Create the new AttributeValue and update the existing relationship
            query = await AttributeUpdateValueQuery.init(db=db, branch=branch, attr=self, user_id=user_id, at=update_at)
            await query.execute(db=db)

        # ---------- Update the Flags ----------
        flag_name = "is_protected"
        if current_attr_data.flag_properties[flag_name] != getattr(self, flag_name):
            changelog.add_property(
                name=flag_name,
                value_current=getattr(self, flag_name),
                value_previous=current_attr_data.flag_properties[flag_name],
            )
            query = await AttributeUpdateFlagQuery.init(
                db=db, branch=branch, attr=self, user_id=user_id, at=update_at, flag_name=flag_name
            )
            await query.execute(db=db)

        # ---------- Update the Node Properties ----------
        for prop_name in self._node_properties:
            current_prop_id = getattr(self, f"{prop_name}_id")
            database_prop = current_attr_data.node_properties.get(prop_name)
            database_prop_id: str | None = database_prop.uuid if database_prop else None
            needs_update = current_prop_id is not None and current_prop_id != database_prop_id
            needs_clear = self.is_clear(prop_name) and database_prop_id
            peer_id = str(current_prop_id) if needs_update else None

            if await self._replace_stored_list(
                db=db,
                prop_name=prop_name,
                peer_id=peer_id,
                database_prop_id=database_prop_id,
                write_branch=branch,
                at=update_at,
                user_id=user_id,
                changelog=changelog,
            ):
                continue

            if not needs_update and not needs_clear:
                continue

            changelog.add_property(
                name=prop_name,
                value_current=current_prop_id,
                value_previous=database_prop_id,
            )
            await self._replace_list(
                db=db,
                prop_name=prop_name,
                peer_id=peer_id,
                write_branch=branch,
                at=update_at,
                user_id=user_id,
            )

        if changelog.has_updates:
            return changelog

        return None

    async def to_graphql(
        self,
        db: InfrahubDatabase,  # noqa: ARG002  # the render signature is shared with objects and relationships
        fields: dict | None = None,
        related_node_ids: set | None = None,
        filter_sensitive: bool = False,
        permissions: dict | None = None,
        include_properties: bool = True,
    ) -> dict:
        """Generate GraphQL Payload for this attribute."""
        response: dict[str, Any] = {"id": self.id}

        if fields and isinstance(fields, dict):
            field_names = fields.keys()
        else:
            # REMOVED updated_at for now, need to investigate further how it's being used today
            field_names = ["__typename", "value"]
            if include_properties:
                field_names += self._node_properties + self._flag_properties

        for field_name in field_names:
            if field_name == "updated_at":
                updated_at = self._get_updated_at()
                response[field_name] = await updated_at.to_graphql() if updated_at else None
                continue

            if field_name == "updated_by":
                response[field_name] = (
                    {
                        "id": self._get_updated_by(),
                        "__kind__": InfrahubKind.ACCOUNT,
                    }
                    if self._get_updated_by()
                    else None
                )
                continue

            if field_name == "__typename":
                response[field_name] = self.get_kind()
                continue

            if field_name == "permissions":
                response[field_name] = {"update_value": permissions["update"]} if permissions else None
                continue

            if field_name == "source":
                response[field_name] = self._source_reference_for_graphql()
                continue

            if field_name == "owner":
                response[field_name] = self._owner_reference_for_graphql()
                continue

            if field_name in {"ownership", "sources"}:
                holder = HolderKey(vertex=HolderVertex.ATTRIBUTE, attribute=self.name)
                reference: dict[str, Any] = {"node_id": self.node.get_id(), "holder": holder}
                if field_name == "sources":
                    reference.update(holder=holder.sources(), tracking_pool_id=self._tracking_pool_id())
                response[field_name] = reference
                continue

            if field_name.startswith("_"):
                field = getattr(self, field_name[1:])
            else:
                field = getattr(self, field_name)

            if field_name == "value" and isinstance(field, Enum):
                if config.SETTINGS.experimental_features.graphql_enums:
                    field = field.name
                else:
                    field = field.value
            if isinstance(field, str):
                response[field_name] = self._filter_sensitive(value=field, filter_sensitive=filter_sensitive)
            elif isinstance(field, int | bool | dict | list):
                response[field_name] = field

            if related_node_ids and self.is_from_profile and self.source_id:
                related_node_ids.add(self.source_id)

        return response

    def _list_holder(self, prop_name: str) -> HolderKey:
        """Return the holder of the list that a single property of the attribute is one entry of."""
        holds = HolderList.OWNERS if prop_name == NodeProperty.OWNER.value else HolderList.SOURCES
        return HolderKey(vertex=HolderVertex.ATTRIBUTE, holds=holds, attribute=self.name)

    async def _replace_list(
        self,
        db: InfrahubDatabase,
        prop_name: str,
        peer_id: str | None,
        write_branch: Branch,
        at: Timestamp,
        user_id: str,
    ) -> None:
        """Replace all own owners or all sources of the attribute with one node, or clear them without a node.

        Without a node, the attribute inherits its owners.

        Raises:
            ValidationError: When the owner or the source is not an active node, or the owner is not an account or an
                account group.

        """
        repository = OwnershipRepository(db=db, branch=self.branch, at=None)
        if peer_id is not None:
            rule = OWNER_RULE if prop_name == NodeProperty.OWNER.value else SOURCE_RULE
            path = f"{self.name}.{prop_name}"
            await check_owner_kinds(lookup=repository, owner_ids=[peer_id], path=path, rule=rule)
            if write_branch.is_global and not self.branch.is_default:
                # An edge on the global branch is visible on all branches, so the default branch must hold the node.
                await check_owner_kinds(
                    lookup=OwnershipRepository(db=db, branch=registry.get_branch_from_registry(), at=None),
                    owner_ids=[peer_id],
                    path=path,
                    rule=rule.on_default_branch(),
                )
        await repository.write(
            node_id=self.node.get_id(),
            holder=self._list_holder(prop_name=prop_name),
            state=StoredOwnerState(owner_ids=(peer_id,) if peer_id is not None else None),
            write_branch=write_branch,
            at=at,
            user_id=user_id,
        )

    async def _replace_stored_list(
        self,
        db: InfrahubDatabase,
        prop_name: str,
        peer_id: str | None,
        database_prop_id: str | None,
        write_branch: Branch,
        at: Timestamp,
        user_id: str,
        changelog: AttributeChangelog,
    ) -> bool:
        """Write the owners or the sources of the attribute when the single property read gives no entry.

        The changelog then records the stored list that the write replaces. A clear reads it for the owners and the
        sources, and a new single entry reads it for the owners only.

        Returns:
            True when the write is handled here: the read gave no single entry, for none, several entries, "no owner"
            or a copy from an object template.

        """
        if database_prop_id or (peer_id is None and not self.is_clear(prop_name)):
            return False
        # A profile sets the single source of each attribute that it fills, so a read here would run for each of them.
        if peer_id is not None and prop_name == NodeProperty.SOURCE.value:
            return False
        holder = self._list_holder(prop_name=prop_name)
        node_id = self.node.get_id()
        stored = await OwnershipRepository(db=db, branch=self.branch, at=None).read(node_ids=[node_id], attributes=True)
        previous = stored[node_id].get(holder) if node_id in stored else None
        previous_ids = previous.owner_ids if previous else None
        if peer_id is None and previous_ids is None:
            return True
        name, value, value_previous = attribute_owners_change(
            owner_ids=None if peer_id is None else (peer_id,),
            previous_owner_ids=previous_ids,
            is_source=prop_name == NodeProperty.SOURCE.value,
        )
        changelog.add_property(name=name, value_current=value, value_previous=value_previous)
        await self._replace_list(
            db=db, prop_name=prop_name, peer_id=peer_id, write_branch=write_branch, at=at, user_id=user_id
        )
        return True

    def _owner_reference_for_graphql(self) -> dict[str, Any] | None:
        """The object `owner` names, for its field resolver to load."""
        if not self.owner_id:
            return None
        return {"id": str(self.owner_id)}

    def _tracking_pool_id(self) -> str | None:
        """The number pool that tracks the value, which the attribute reports ahead of the sources a user sets."""
        if self.schema.kind in POOL_TRACKED_ATTRIBUTE_KINDS and (tracking_pool := self.tracking_pool) is not None:
            return tracking_pool.pool_id
        return None

    def _source_reference_for_graphql(self) -> dict[str, Any] | None:
        """The object `source` names, for its field resolver to load: a tracking pool ahead of a user-set source."""
        if (tracking_pool_id := self._tracking_pool_id()) is not None:
            return {"id": tracking_pool_id, "__kind__": InfrahubKind.NUMBERPOOL}
        if self.source_id:
            return {"id": str(self.source_id)}
        return None

    def _filter_sensitive(self, value: str, filter_sensitive: bool) -> str:
        if filter_sensitive and self.schema.kind in {"HashedPassword", "Password"}:
            return "***"

        return value

    async def from_graphql(self, data: dict) -> bool:
        """Update attr from GraphQL payload; records `from_pool` without drawing from it."""
        changed = False
        self.value_presence = PayloadPresence.of(data=data, key="value")
        self.from_pool_presence = PayloadPresence.of(data=data, key="from_pool")
        self.is_default_presence = PayloadPresence.of(data=data, key="is_default")
        if "value" in data:
            if self.is_enum:
                value_to_set = self.schema.convert_value_to_enum(data["value"])
            else:
                value_to_set = data["value"]
                if value_to_set is not None:
                    self.validate(value=value_to_set, name=self.name, schema=self.schema)
                    value_to_set = self._normalize_value(value_to_set)
            if value_to_set != self.value:
                self.value = value_to_set
                changed = True
        if "from_pool" in data:
            self.from_pool = data["from_pool"]
            changed = True

        if changed and self.is_from_profile:
            self.is_from_profile = False
            self.clear_source()

        if "is_default" in data and not self.is_default:
            self.is_default = True
            changed = True

            if "value" not in data:
                self.set_default_value()

        if "is_protected" in data and data["is_protected"] != self.is_protected:
            self.is_protected = data["is_protected"]
            changed = True

        if "source" in data and SOURCES_KEY not in data and data["source"] != self.source_id:
            self.source = data["source"]
            changed = True
        if "owner" in data and OWNERS_KEY not in data and data["owner"] != self.owner_id:
            self.owner = data["owner"]
            changed = True

        return changed

    def get_db_node_type(self) -> AttributeDBNodeType:
        if is_large_attribute_type(self.get_kind()):
            return AttributeDBNodeType.DEFAULT
        return AttributeDBNodeType.INDEXED

    def get_create_data(self, node_schema: MainSchemaTypes) -> AttributeCreateData:
        branch = self.branch
        hierarchy_level = branch.hierarchy_level
        if self.schema.branch == BranchSupportType.AGNOSTIC:
            branch = registry.get_global_branch()
            hierarchy_level = 1
        elif self.schema.branch == BranchSupportType.LOCAL and self.node._schema.branch == BranchSupportType.AGNOSTIC:
            branch = registry.get_global_branch()
            hierarchy_level = 1
        data = AttributeCreateData(
            uuid=str(UUIDT()),
            name=self.name,
            type=self.get_kind(),
            branch=branch.name,
            status="active",
            branch_level=hierarchy_level,
            branch_support=self.schema.branch.value if self.schema.branch is not None else node_schema.branch,
            content=self.to_db(),
            is_default=self.is_default,
            is_protected=self.is_protected,
        )
        if self.source_id:
            data.source_prop.append(NodePropertyData(name="source", peer_id=self.source_id))

        if self.owner_id:
            data.owner_prop.append(NodePropertyData(name="owner", peer_id=self.owner_id))

        if (tracking_pool := self.tracking_pool) is not None and self.value is not None:
            allocated_value = self.value if tracking_pool.provenance is PoolRecordProvenance.ALLOCATED else None
            data.pool_prop.append(
                PoolPropertyData(name="pool", peer_id=tracking_pool.pool_id, allocated_value=allocated_value)
            )

        return data


class AnyAttribute(BaseAttribute):
    type = Any
    value: Any

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        pass

    @classmethod
    def deserialize_from_string(cls, value_as_string: str) -> Any:
        return value_as_string


class AnyAttributeOptional(AnyAttribute):
    @classmethod
    def deserialize_from_string(cls, value_as_string: str) -> Any:
        return value_as_string


class String(BaseAttribute):
    type = str
    value: str

    @classmethod
    def validate_content(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        if value is not None and not is_large_attribute_type(schema.kind):
            validate_string_length(value=str(value))
        super().validate_content(value=value, name=name, schema=schema)


class StringOptional(String):
    value: str | None


class HashedPassword(BaseAttribute):
    type = str
    value: str

    def serialize_value(self) -> str:
        """Serialize the value before storing it in the database."""
        return hash_password(self.value)


class HashedPasswordOptional(HashedPassword):
    value: str | None


class Integer(BaseAttribute):
    type = int
    value: int

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Make sure boolean objects are not accepted as value.

        Need to override `validate_format`
        as `isinstance(True, int)` is True.

        Raises:
            ValidationError: When the value type does not match the expected type.

        """
        value_to_check = value
        if schema.enum and isinstance(value, Enum):
            value_to_check = value.value

        # Note that we might want to do this check directly in parent function.
        if value_to_check.__class__ != cls.type:
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"})

    @classmethod
    def validate_content(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Refuse a number the database cannot store, then apply the checks shared by every attribute.

        Raises:
            ValidationError: When the value is outside the supported range of numbers, or fails a shared check.

        """
        value_to_check = value.value if schema.enum and isinstance(value, Enum) else value
        if not MIN_SUPPORTED_INTEGER <= value_to_check <= MAX_SUPPORTED_INTEGER:
            raise ValidationError(
                {
                    name: (
                        f"{value} is outside the supported range of numbers "
                        f"({MIN_SUPPORTED_INTEGER} to {MAX_SUPPORTED_INTEGER})"
                    )
                }
            )
        super().validate_content(value=value, name=name, schema=schema)


class IntegerOptional(Integer):
    value: int | None


class Boolean(BaseAttribute):
    type = bool
    value: bool


class BooleanOptional(Boolean):
    value: bool | None


class DateTime(BaseAttribute):
    type = str
    value: str

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        super().validate_format(value=value, name=name, schema=schema)

        if not value and schema.optional:
            return

        try:
            Timestamp(value)
        except TimestampFormatError as exc:
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"}) from exc


class DateTimeOptional(DateTime):
    value: str | None


class Dropdown(BaseAttribute):
    type = str
    value: str

    @property
    def color(self) -> str:
        """Return the color for the current value."""
        if self.schema.choices:
            selected = [choice for choice in self.schema.choices if choice.name == self.value]
            if selected and selected[0].color:
                return selected[0].color

        return ""

    @property
    def description(self) -> str:
        """Return the description for the current value."""
        if self.schema.choices:
            selected = [choice for choice in self.schema.choices if choice.name == self.value]
            if selected and selected[0].description:
                return selected[0].description

        return ""

    @property
    def label(self) -> str:
        """Return the label for the current value."""
        if self.schema.choices:
            selected = [choice for choice in self.schema.choices if choice.name == self.value]
            if selected and selected[0].label:
                return selected[0].label

        return ""

    @staticmethod
    def get_allowed_property_in_path() -> list[str]:
        return ["color", "description", "label", "value"]

    @classmethod
    def validate_content(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Validate the content of the dropdown.

        Raises:
            ValidationError: When the value is not one of the allowed dropdown choices.

        """
        super().validate_content(value=value, name=name, schema=schema)
        values = [choice.name for choice in schema.choices]
        if value not in values:
            raise ValidationError({name: f"{value} must be one of {', '.join(sorted(values))!r}"})


class DropdownOptional(Dropdown):
    value: str | None


class URL(BaseAttribute):
    type = str
    value: str

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        super().validate_format(value=value, name=name, schema=schema)

        if not is_valid_url(value):
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"})


class URLOptional(URL):
    value: str | None


class IPNetwork(BaseAttribute):
    type = str
    value: str

    @staticmethod
    def get_allowed_property_in_path() -> list[str]:
        return [
            "binary_address",
            "broadcast_address",
            "hostmask",
            "netmask",
            "num_addresses",
            "prefixlen",
            "value",
            "version",
            "with_hostmask",
            "with_netmask",
        ]

    @property
    def obj(self) -> ipaddress.IPv4Network | ipaddress.IPv6Network:
        """Return an ipaddress interface object.

        Raises:
            ValueError: When the IP network value has not been defined.

        """
        if not self.value:
            raise ValueError("value for IPNetwork must be defined")
        return ipaddress.ip_network(str(self.value))

    @property
    def broadcast_address(self) -> str | None:
        """Return the broadcast address of the ip network."""
        if not self.value:
            return None
        return str(self.obj.broadcast_address)

    @property
    def hostmask(self) -> str | None:
        """Return the hostmask of the ip network."""
        if not self.value:
            return None
        return str(self.obj.hostmask)

    @property
    def netmask(self) -> str | None:
        """Return the netmask of the ip network."""
        if not self.value:
            return None
        return str(self.obj.netmask)

    @property
    def network_address(self) -> str | None:
        """Return the netmask of the ip network."""
        if not self.value:
            return None
        return str(self.obj.network_address)

    @property
    def network_address_integer(self) -> int:
        """Return the network address of the ip network in integer format."""
        return int(self.obj.network_address)

    @property
    def network_address_binary(self) -> str:
        """Return the network address of the ip network in binary format."""
        return convert_ip_to_binary_str(obj=self.obj)

    @property
    def prefixlen(self) -> int | None:
        """Return the prefix length the ip network."""
        if not self.value:
            return None
        return ipaddress.ip_network(str(self.value)).prefixlen

    @property
    def num_addresses(self) -> int | None:
        """Return the number of possible addresses in the ip network."""
        if not self.value:
            return None
        return ipaddress.ip_network(str(self.value)).num_addresses

    @property
    def version(self) -> int | None:
        """Return the IP version of the ip network."""
        if not self.value:
            return None
        return ipaddress.ip_network(str(self.value)).version

    @property
    def with_hostmask(self) -> str | None:
        """Return the network ip and the associated hostmask of the ip network."""
        if not self.value:
            return None
        return ipaddress.ip_network(str(self.value)).with_hostmask

    @property
    def with_netmask(self) -> str | None:
        """Return the network ip and the associated netmask of the ip network."""
        if not self.value:
            return None
        return ipaddress.ip_network(str(self.value)).with_netmask

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Validate the format of the attribute.

        Args:
            value (Any): value to validate
            name (str): name of the attribute to include in a potential error message
            schema (AttributeSchema): schema for this attribute

        Raises:
            ValidationError: Format of the attribute value is not valid

        """
        super().validate_format(value=value, name=name, schema=schema)

        try:
            ipaddress.ip_network(value)
        except ValueError as exc:
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"}) from exc

    @classmethod
    def _normalize_value(cls, value: Any) -> str:
        return ipaddress.ip_network(value).with_prefixlen

    def get_db_node_type(self) -> AttributeDBNodeType:
        if self.value is not None:
            return AttributeDBNodeType.IPNETWORK
        return super().get_db_node_type()

    def to_db(self) -> dict[str, Any]:
        data = super().to_db()

        if self.value is not None:
            data["version"] = self.version
            data["binary_address"] = self.network_address_binary
            data["prefixlen"] = self.prefixlen
            # data["num_addresses"] = self.num_addresses

        return data


class IPNetworkOptional(IPNetwork):
    value: str | None


class IPHost(BaseAttribute):
    type = str
    value: str

    @staticmethod
    def get_allowed_property_in_path() -> list[str]:
        return [
            "binary_address",
            "hostmask",
            "ip",
            "netmask",
            "prefixlen",
            "value",
            "version",
            "with_hostmask",
            "with_netmask",
        ]

    @property
    def obj(self) -> ipaddress.IPv4Interface | ipaddress.IPv6Interface:
        """Return the ip address without a prefix or subnet mask.

        Raises:
            ValueError: When the IP host value has not been defined.

        """
        if not self.value:
            raise ValueError("value for IPHost must be defined")
        return ipaddress.ip_interface(str(self.value))

    @property
    def ip(self) -> str | None:
        """Return the ip address without a prefix or subnet mask."""
        if not self.value:
            return None
        return str(self.obj.ip)

    @property
    def hostmask(self) -> str | None:
        """Return the hostmask of the ip address."""
        if not self.value:
            return None
        return str(self.obj.hostmask)

    @property
    def netmask(self) -> str | None:
        """Return the netmask of the ip address."""
        if not self.value:
            return None
        return str(self.obj.netmask)

    @property
    def network(self) -> str | None:
        """Return the network encapsuling the ip address."""
        if not self.value:
            return None
        return str(self.obj.network)

    @property
    def prefixlen(self) -> int | None:
        """Return the prefix length of the ip address."""
        if not self.value:
            return None
        return self.obj.network.prefixlen

    @property
    def version(self) -> int | None:
        """Return the IP version of the ip address."""
        if not self.value:
            return None
        return self.obj.version

    @property
    def with_hostmask(self) -> str | None:
        """Return the ip address and the associated hostmask of the ip address."""
        if not self.value:
            return None
        return self.obj.with_hostmask

    @property
    def with_netmask(self) -> str | None:
        """Return the ip address and the associated netmask of the ip address."""
        if not self.value:
            return None
        return self.obj.with_netmask

    @property
    def ip_integer(self) -> int:
        """Return the ip address in binary format."""
        return int(self.obj)

    @property
    def ip_binary(self) -> str:
        """Return the ip address in binary format."""
        return convert_ip_to_binary_str(obj=self.obj)

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Validate the format of the attribute.

        Args:
            value (Any): value to validate
            name (str): name of the attribute to include in a potential error message
            schema (AttributeSchema): schema for this attribute

        Raises:
            ValidationError: Format of the attribute value is not valid

        """
        super().validate_format(value=value, name=name, schema=schema)

        try:
            ipaddress.ip_interface(value)
        except ValueError as exc:
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"}) from exc

    @classmethod
    def _normalize_value(cls, value: Any) -> str:
        return ipaddress.ip_interface(value).with_prefixlen

    def get_db_node_type(self) -> AttributeDBNodeType:
        if self.value is not None:
            return AttributeDBNodeType.IPHOST
        return super().get_db_node_type()

    def to_db(self) -> dict[str, Any]:
        data = super().to_db()

        if self.value is not None:
            data["version"] = self.version
            data["binary_address"] = self.ip_binary
            data["prefixlen"] = self.prefixlen

        return data


class IPHostOptional(IPHost):
    value: str | None


class IPAddress(BaseAttribute):
    type = str
    value: str

    @staticmethod
    def get_allowed_property_in_path() -> list[str]:
        return ["binary_address", "value", "version"]

    @property
    def obj(self) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
        """Return the bare ip address without a prefix or subnet mask.

        Raises:
            ValueError: When the IP address value has not been defined.

        """
        if not self.value:
            raise ValueError("value for IPAddress must be defined")
        return ipaddress.ip_address(str(self.value))

    @property
    def version(self) -> int | None:
        """Return the IP version of the ip address."""
        if not self.value:
            return None
        return self.obj.version

    @property
    def ip_integer(self) -> int:
        """Return the ip address as an integer."""
        return int(self.obj)

    @property
    def ip_binary(self) -> str:
        """Return the ip address in binary format."""
        return convert_ip_to_binary_str(obj=self.obj)

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Validate the format of the attribute.

        A bare address is required, so any prefix length or netmask suffix is rejected.

        Args:
            value (Any): value to validate
            name (str): name of the attribute to include in a potential error message
            schema (AttributeSchema): schema for this attribute

        Raises:
            ValidationError: Format of the attribute value is not valid

        """
        super().validate_format(value=value, name=name, schema=schema)

        try:
            ipaddress.ip_address(value)
        except ValueError as exc:
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"}) from exc

    @classmethod
    def _normalize_value(cls, value: Any) -> str:
        return str(ipaddress.ip_address(value))

    def get_db_node_type(self) -> AttributeDBNodeType:
        if self.value is not None:
            return AttributeDBNodeType.IPHOST
        return super().get_db_node_type()

    def to_db(self) -> dict[str, Any]:
        data = super().to_db()

        if self.value is not None:
            data["version"] = self.version
            data["binary_address"] = self.ip_binary
            # The shared AttributeIPHost vertex requires prefixlen, and neo4j refuses to MERGE on a
            # null property. A bare address is a single host, so its prefix length is the maximum.
            data["prefixlen"] = self.obj.max_prefixlen

        return data


class IPAddressOptional(IPAddress):
    value: str | None


class MacAddress(BaseAttribute):
    type = str
    value: str

    @property
    def obj(self) -> netaddr.EUI:
        """Return the MAC address.

        Raises:
            ValueError: When the MAC address value has not been defined.

        """
        if not self.value:
            raise ValueError("value for MAC address must be defined")
        return netaddr.EUI(addr=self.value)

    @property
    def oui(self) -> str | None:
        """Return the OUI (Organisationally Unique Identifier) for the MAC address."""
        if not self.value:
            return None
        try:
            return str(self.obj.oui)
        except netaddr.NotRegisteredError:
            # Workaround OUI lookup failure
            # netaddr might not be up-to-date, or actual OUI just not exist (i.e. random mac address)
            return str(self.obj).removesuffix(f"-{self.ei}")

    @property
    def ei(self) -> str | None:
        """Return the EI (Extension Identifier) for the MAC address."""
        if not self.value:
            return None
        return self.obj.ei

    @property
    def version(self) -> int | None:
        """Return the version of the MAC address."""
        if not self.value:
            return None
        return self.obj.version

    @property
    def binary(self) -> str | None:
        """Return the MAC address in binary format."""
        if not self.value:
            return None
        return self.obj.bin

    @property
    def eui48(self) -> str | None:
        if not self.value:
            return None
        return self.obj.format(dialect=netaddr.mac_eui48)

    @property
    def eui64(self) -> str | None:
        if not self.value:
            return None
        return str(self.obj.eui64())

    @property
    def bare(self) -> str | None:
        if not self.value:
            return None
        return self.obj.format(dialect=netaddr.mac_bare)

    @property
    def dot_notation(self) -> str | None:
        if not self.value:
            return None
        return self.obj.format(dialect=netaddr.mac_cisco)

    @property
    def semicolon_notation(self) -> str | None:
        if not self.value:
            return None
        return self.obj.format(dialect=netaddr.mac_unix)

    @property
    def split_notation(self) -> str | None:
        if not self.value:
            return None
        return self.obj.format(dialect=netaddr.mac_pgsql)

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        """Validate the format of the attribute.

        Args:
            value (Any): value to validate
            name (str): name of the attribute to include in a potential error message
            schema (AttributeSchema): schema for this attribute

        Raises:
            ValidationError: Format of the attribute value is not valid

        """
        super().validate_format(value=value, name=name, schema=schema)

        if not netaddr.valid_mac(addr=str(value)):
            raise ValidationError({name: f"{value} is not a valid {schema.kind}"})

    @classmethod
    def _normalize_value(cls, value: Any) -> str:
        return netaddr.EUI(addr=value).format(dialect=netaddr.mac_unix_expanded).upper()

    def serialize_value(self) -> str:
        """Serialize the value as standard EUI-48 or EUI-64 before storing it in the database."""
        return self._normalize_value(self.value)

    @staticmethod
    def get_allowed_property_in_path() -> list[str]:
        return [
            "bare",
            "binary",
            "dot_notation",
            "ei",
            "eui48",
            "eui64",
            "oui",
            "semicolon_notation",
            "split_notation",
            "value",
            "version",
        ]


class MacAddressOptional(MacAddress):
    value: str | None


class ListAttribute(BaseAttribute):
    type = list
    value: list[Any]

    @classmethod
    def deserialize_from_string(cls, value_as_string: str) -> Any:
        if value_as_string:
            return ujson.loads(value_as_string)
        return []

    def serialize_value(self) -> str:
        """Serialize the value before storing it in the database."""
        return ujson.dumps(self.value)

    def deserialize_value(self, data: AttributeFromDB) -> Any:
        """Deserialize the value (potentially) coming from the database."""
        if isinstance(data.value, str | bytes):
            return ujson.loads(data.value)
        return data.value

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        value_to_check = value

        if isinstance(value, str):
            try:
                value_to_check = cls.deserialize_from_string(value_as_string=value)
            except ujson.JSONDecodeError as exc:
                raise ValidationError({name: f"{value} is not a valid JSON list"}) from exc
        super().validate_format(value=value_to_check, name=name, schema=schema)


class ListAttributeOptional(ListAttribute):
    value: list[Any] | None


class IndexedListAttribute(ListAttributeOptional):
    """List attribute that is indexed in the database when within size limits.

    Unlike regular List attributes, the serialized value receives the
    AttributeValueIndexed label when it fits within Neo4j indexing limits.
    Oversized values fall back to non-indexed storage with a warning.
    """

    def _is_within_index_limit(self) -> bool:
        if self.value is None:
            return True
        serialized = self.serialize_value()
        return not (isinstance(serialized, str) and 3 + len(serialized.encode("utf-8")) >= MAX_STRING_LENGTH)

    def get_db_node_type(self) -> AttributeDBNodeType:
        if self._is_within_index_limit():
            return AttributeDBNodeType.INDEXED
        return AttributeDBNodeType.DEFAULT

    def to_db(self) -> dict[str, Any]:
        data = super().to_db()
        if not self._is_within_index_limit():
            log.warning(
                "List attribute value exceeds maximum indexed string length, storing without index",
                attribute_name=self.name,
            )
        return data


class JSONAttribute(BaseAttribute):
    type = (dict, list)
    value: dict | list

    @classmethod
    def deserialize_from_string(cls, value_as_string: str) -> Any:
        if value_as_string:
            return ujson.loads(value_as_string)
        return {}

    def serialize_value(self) -> str:
        """Serialize the value before storing it in the database."""
        return ujson.dumps(self.value)

    def deserialize_value(self, data: AttributeFromDB) -> Any:
        """Deserialize the value (potentially) coming from the database."""
        if data.value and isinstance(data.value, str | bytes):
            return ujson.loads(data.value)
        return data.value

    @classmethod
    def validate_format(cls, value: Any, name: str, schema: AttributeSchema) -> None:
        value_to_check = value

        if isinstance(value, str):
            try:
                value_to_check = cls.deserialize_from_string(value_as_string=value)
            except ujson.JSONDecodeError as exc:
                raise ValidationError({name: f"{value} is not valid JSON"}) from exc
        super().validate_format(value=value_to_check, name=name, schema=schema)


class JSONAttributeOptional(JSONAttribute):
    value: dict | list | None

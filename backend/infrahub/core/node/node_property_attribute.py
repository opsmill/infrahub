from __future__ import annotations

from abc import abstractmethod
from copy import copy
from enum import Enum
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Self, TypeVar

from infrahub.computed_attribute.jinja2 import InfrahubJinja2Template
from infrahub.core.constants.schema import DISPLAY_LABEL_ATTRIBUTE_NAME, HFID_ATTRIBUTE_NAME
from infrahub.core.query.node import AttributeFromDB
from infrahub.core.schema import NodeSchema, ProfileSchema, TemplateSchema
from infrahub.core.schema.basenode_schema import build_node_property_attribute_schema

from ..attribute import BaseAttribute, IndexedListAttribute, StringOptional

if TYPE_CHECKING:
    from infrahub.core.constants import BranchSupportType
    from infrahub.core.node import Node
    from infrahub.core.schema import NodeSchema, ProfileSchema, TemplateSchema
    from infrahub.core.schema.attribute_schema import AttributeSchema
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase

T = TypeVar("T")

MAX_CACHED_LABEL_TEMPLATES = 1024


@lru_cache(maxsize=MAX_CACHED_LABEL_TEMPLATES)
def get_template_variables(template: str) -> tuple[str, ...]:
    """Return the variables that a display label template reads.

    The text alone decides the variables, so the nodes that share a template share one parse of it.
    """
    return tuple(InfrahubJinja2Template(template=template).get_variables())


@lru_cache
def get_node_property_attribute_schema(name: str, branch: BranchSupportType) -> AttributeSchema:
    """Return the attribute schema of a node label, shared by every node with the same branch support.

    A caller must not change the returned schema.
    """
    return build_node_property_attribute_schema(name=name, branch=branch)


class NodePropertyAttribute[T]:
    """A node property attribute is a construct that seats between a property and an attribute.

    View it as a property, set at the node level but stored in the database as an attribute. It usually is something computed from other components of
    a node, such as its attributes and its relationships.
    """

    def __init__(
        self,
        node_schema: NodeSchema | ProfileSchema | TemplateSchema,
        template: T | None,
        value: AttributeFromDB | T | None = None,
    ) -> None:
        self.node_schema = node_schema

        self.node_attributes: list[str] = []
        self.node_relationships: list[str] = []

        self.template = template
        self._value = value
        self._manually_assigned = False

        self.schema: AttributeSchema

        self.analyze_variables()

    def copy(self) -> Self:
        """Return a copy whose value can be set without changing the value of this one."""
        duplicate = copy(self)
        duplicate._value = copy(self._value)
        return duplicate

    def needs_update(self, fields: set[str] | None) -> bool:
        """Tell if this node property attribute must be recomputed given a list of updated fields of a node."""
        if self._manually_assigned or not fields:
            return True
        for field in fields:
            if field in self.node_attributes or field in self.node_relationships:
                return True

        return False

    @property
    def attribute_value(self) -> AttributeFromDB | dict[str, T | None]:
        if isinstance(self._value, AttributeFromDB):
            return self._value
        return {"value": self._value}

    def set_value(self, value: T | None, manually_assigned: bool = False) -> None:
        """Force the value of the node property attribute to the given one."""
        if isinstance(self._value, AttributeFromDB):
            self._value.value = value
        else:
            self._value = value

        if manually_assigned:
            self._manually_assigned = True

    def get_value(self, node: Node, at: Timestamp) -> T | None:
        if isinstance(self._value, AttributeFromDB):
            attr = self.get_node_attribute(node=node, at=at)
            return attr.value  # type: ignore

        return self._value

    @abstractmethod
    def analyze_variables(self) -> None: ...

    @abstractmethod
    async def compute(self, db: InfrahubDatabase, node: Node) -> None: ...

    @abstractmethod
    def get_node_attribute(self, node: Node, at: Timestamp) -> BaseAttribute: ...


class DisplayLabel(NodePropertyAttribute[str]):
    def __init__(
        self,
        node_schema: NodeSchema | ProfileSchema | TemplateSchema,
        template: str | None,
        value: AttributeFromDB | str | None = None,
    ) -> None:
        super().__init__(node_schema=node_schema, template=template, value=value)

        self.schema = get_node_property_attribute_schema(name=DISPLAY_LABEL_ATTRIBUTE_NAME, branch=node_schema.branch)

    @property
    def is_jinja2_template(self) -> bool:
        if self.template is None:
            return False

        return any(c in self.template for c in "{}")

    def _analyze_plain_value(self) -> None:
        if self.template is None or "__" not in self.template:
            return

        items = self.template.split("__", maxsplit=1)
        if items[0] not in self.node_schema.attribute_names:
            raise ValueError(f"{items[0]} is not an attribute of {self.node_schema.kind}")

        self.node_attributes.append(items[0])

    def _analyze_jinja2_value(self) -> None:
        if self.template is None or not self.is_jinja2_template:
            return

        for variable in get_template_variables(template=self.template):
            items = variable.split("__", maxsplit=1)
            if items[0] in self.node_schema.attribute_names:
                self.node_attributes.append(items[0])
            elif items[0] in self.node_schema.relationship_names:
                self.node_relationships.append(items[0])
            else:
                raise ValueError(f"{items[0]} is neither an attribute or a relationship of {self.node_schema.kind}")

    def analyze_variables(self) -> None:
        """Look at variables used in the display label and record attributes and relationships required to compute it."""
        if not self.is_jinja2_template:
            self._analyze_plain_value()
        else:
            self._analyze_jinja2_value()

    async def compute(self, db: InfrahubDatabase, node: Node) -> None:
        """Update the display label value by recomputing it from the template.

        Raises:
            ValueError: When the node's schema does not match the schema bound to this property.

        """
        if self.template is None or self._manually_assigned:
            return

        if node.get_schema() != self.node_schema:
            raise ValueError(
                f"display_label for schema {self.node_schema.kind} cannot be rendered for node {node.get_schema().kind} {node.id}"
            )

        if not self.is_jinja2_template:
            path_value = await node.get_path_value(db=db, path=self.template)
            if path_value is not None:
                # Use .value for enum to keep compat with old style display label
                self.set_value(value=str(path_value if not isinstance(path_value, Enum) else path_value.value))
            return

        variables: dict[str, Any] = {}
        for variable in get_template_variables(template=self.template):
            variables[variable] = await node.get_path_value(db=db, path=variable)

        jinja2_template = InfrahubJinja2Template(template=self.template)
        self.set_value(value=await jinja2_template.render(variables=variables))

    def get_node_attribute(self, node: Node, at: Timestamp) -> StringOptional:
        """Return a node attribute that can be stored in the database for this display label and node."""
        return StringOptional(
            name="display_label",
            schema=self.schema,
            branch=node.get_branch(),
            at=at,
            node=node,
            data=self.attribute_value,
        )


class HumanFriendlyIdentifier(NodePropertyAttribute[list[str]]):
    def __init__(
        self,
        node_schema: NodeSchema | ProfileSchema | TemplateSchema,
        template: list[str] | None,
        value: AttributeFromDB | list[str] | None = None,
    ) -> None:
        super().__init__(node_schema=node_schema, template=template, value=value)

        self.schema = get_node_property_attribute_schema(name=HFID_ATTRIBUTE_NAME, branch=node_schema.branch)

    def _analyze_single_variable(self, value: str) -> None:
        items = value.split("__", maxsplit=1)
        if items[0] in self.node_schema.attribute_names:
            self.node_attributes.append(items[0])
        elif items[0] in self.node_schema.relationship_names:
            self.node_relationships.append(items[0])
        else:
            raise ValueError(f"{items[0]} is neither an attribute or a relationship of {self.node_schema.kind}")

    def analyze_variables(self) -> None:
        """Look at variables used in the HFID and record attributes and relationships required to compute it."""
        for item in self.template or []:
            self._analyze_single_variable(value=item)

    async def compute(self, db: InfrahubDatabase, node: Node) -> None:
        """Update the HFID value by recomputing it from the template.

        Raises:
            ValueError: When the node's schema does not match the schema bound to this property.

        """
        if self.template is None or self._manually_assigned:
            return

        if node.get_schema() != self.node_schema:
            raise ValueError(
                f"human_friendly_id for schema {self.node_schema.kind} cannot be computed for node {node.get_schema().kind} {node.id}"
            )

        value: list[str] = []
        for path in self.template:
            path_value = await node.get_path_value(db=db, path=path)
            # Use .value for enum to be consistent with display label
            raw_value = path_value.value if isinstance(path_value, Enum) else path_value
            value.append(str(raw_value))

        self.set_value(value=value)

    def get_node_attribute(self, node: Node, at: Timestamp) -> IndexedListAttribute:
        """Return a node attribute that can be stored in the database for this HFID and node."""
        return IndexedListAttribute(
            name="human_friendly_id",
            schema=self.schema,
            branch=node.get_branch(),
            at=at,
            node=node,
            data=self.attribute_value,
        )

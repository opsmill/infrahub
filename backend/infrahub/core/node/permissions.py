from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING, Any, ClassVar, Self

from infrahub.core.account import GlobalPermission, ObjectPermission
from infrahub.core.constants import SYSTEM_USER_ID, PermissionAppliesTo
from infrahub.workers.dependencies import get_change_check

from . import Node

if TYPE_CHECKING:
    from infrahub.core.timestamp import Timestamp
    from infrahub.database import InfrahubDatabase


def _raw_value(node: Node, attribute: str) -> Any:
    value = node.get_attribute(name=attribute).value
    return value.value if isinstance(value, Enum) else value


def _applies_to(node: Node) -> str:
    """Return the nodes that the permission applies to, and all nodes on a branch whose schema has no such value."""
    if "applies_to" not in node.get_schema().attribute_names:
        return PermissionAppliesTo.ALL_OBJECTS.value
    return _raw_value(node, "applies_to")


class CoreGlobalPermission(Node):
    ATTRIBUTES_OF_COMPUTED_FIELDS: ClassVar[dict[str, tuple[str, ...]]] = {
        "identifier": ("display_label", "action", "decision")
    }

    async def save(
        self,
        db: InfrahubDatabase,
        user_id: str = SYSTEM_USER_ID,
        at: Timestamp | None = None,
        fields: list[str] | None = None,
    ) -> Self:
        """Create or update the permission, when this edition supports its values.

        Raises:
            EnterpriseRequiredError: When the permission holds a value that needs Infrahub Enterprise.

        """
        get_change_check().validate_permission(
            permission=GlobalPermission(action=_raw_value(self, "action"), decision=_raw_value(self, "decision"))
        )
        return await super().save(db=db, user_id=user_id, at=at, fields=fields)

    async def to_graphql(
        self,
        db: InfrahubDatabase,
        fields: dict | None = None,
        related_node_ids: set | None = None,
        filter_sensitive: bool = False,
        permissions: dict | None = None,
        include_properties: bool = True,
    ) -> dict:
        response = await super().to_graphql(
            db,
            fields=fields,
            related_node_ids=related_node_ids,
            filter_sensitive=filter_sensitive,
            permissions=permissions,
            include_properties=include_properties,
        )

        if fields and "identifier" in fields:
            response["identifier"] = {"value": await self.get_display_label(db=db)}

        return response


class CoreObjectPermission(Node):
    ATTRIBUTES_OF_COMPUTED_FIELDS: ClassVar[dict[str, tuple[str, ...]]] = {
        "identifier": ("display_label", "namespace", "name", "action", "decision", "applies_to")
    }

    async def save(
        self,
        db: InfrahubDatabase,
        user_id: str = SYSTEM_USER_ID,
        at: Timestamp | None = None,
        fields: list[str] | None = None,
    ) -> Self:
        """Create or update the permission, when this edition supports its values.

        Raises:
            EnterpriseRequiredError: When the permission holds a value that needs Infrahub Enterprise.

        """
        get_change_check().validate_permission(
            permission=ObjectPermission(
                namespace=_raw_value(self, "namespace"),
                name=_raw_value(self, "name"),
                action=_raw_value(self, "action"),
                decision=_raw_value(self, "decision"),
                applies_to=_applies_to(self),
            )
        )
        return await super().save(db=db, user_id=user_id, at=at, fields=fields)

    async def to_graphql(
        self,
        db: InfrahubDatabase,
        fields: dict | None = None,
        related_node_ids: set | None = None,
        filter_sensitive: bool = False,
        permissions: dict | None = None,
        include_properties: bool = True,
    ) -> dict:
        response = await super().to_graphql(
            db,
            fields=fields,
            related_node_ids=related_node_ids,
            filter_sensitive=filter_sensitive,
            permissions=permissions,
            include_properties=include_properties,
        )

        if fields and "identifier" in fields:
            response["identifier"] = {"value": await self.get_display_label(db=db)}

        return response

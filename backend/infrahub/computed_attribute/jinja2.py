from __future__ import annotations

from enum import Enum
from typing import TYPE_CHECKING

from infrahub_sdk.template import Jinja2Template

from infrahub.core.constants import PermissionAction, PermissionAppliesTo, PermissionDecision

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from infrahub_sdk import InfrahubClient

__all__ = ["InfrahubJinja2Template"]


def _value_to_permission_decision_name(value: int | str | Enum) -> str:
    """Convert a permission decision value to its enum member name.

    Usage example: `{{ decision__value | value_to_permission_decision_name }}` will return `"ALLOW_ALL"` for value `6`.

    Raises:
        ValueError: When the provided value is not a valid integer or does not match a member of the
            `PermissionDecision` enum.

    """
    raw_value = value.value if isinstance(value, Enum) else value

    try:
        int_value = int(raw_value)
    except ValueError as exc:
        msg = f"Value '{value}' is not a valid int for permission decision value: {exc}"
        raise ValueError(msg) from exc

    try:
        return PermissionDecision(int_value).name
    except ValueError as exc:
        msg = f"Value '{int_value}' not found in enum 'PermissionDecision': {exc}"
        raise ValueError(msg) from exc


def _value_to_permission_action_name(value: str | Enum) -> str:
    """Convert a permission action value to its enum member name.

    Usage examples:
    - `{{ action__value | value_to_permission_action_name }}` will return `"CREATE"` for value `"create"` for object permissions.
    - `{{ action__value | value_to_permission_action_name }}` will return `"SUPER_ADMIN"` for value `"super_admin"` for global permissions.

    Raises:
        ValueError: When the provided value does not match a member of the `PermissionAction` enum.

    """
    if isinstance(value, Enum):
        value = value.value

    try:
        return PermissionAction(str(value)).name
    except ValueError as exc:
        msg = f"Value '{value}' not found in enum 'PermissionAction': {exc}"
        raise ValueError(msg) from exc


def _permission_applies_to_suffix(value: str | Enum) -> str:
    """Return the label part for the nodes that a permission applies to, and nothing for all nodes.

    Usage example: `{{ applies_to__value | permission_applies_to_suffix }}` will return `":owned_objects"` for value
    `"owned_objects"`, and `""` for value `"all_objects"`.
    """
    raw_value = value.value if isinstance(value, Enum) else value
    return "" if raw_value == PermissionAppliesTo.ALL_OBJECTS.value else f":{raw_value}"


FILTERS: dict[str, Callable[..., str]] = {
    "value_to_permission_decision_name": _value_to_permission_decision_name,
    "value_to_permission_action_name": _value_to_permission_action_name,
    "permission_applies_to_suffix": _permission_applies_to_suffix,
}


class InfrahubJinja2Template(Jinja2Template):
    """Extend SDK's `Jinja2Template` with Infrahub server-specific filters pre-configured."""

    def __init__(
        self,
        template: str | Path,
        template_directory: Path | None = None,
        filters: dict[str, Callable[..., str]] | None = None,
        client: InfrahubClient | None = None,
    ) -> None:
        super().__init__(
            template=template,
            template_directory=template_directory,
            filters={**FILTERS, **(filters or {})},
            client=client,
        )

    def get_referenced_root_fields(self) -> set[str]:
        """Root schema field names the template depends on (the segment before ``__``).

        A variable such as ``owner__name__value`` resolves to the root field ``owner``; ``__`` is
        the schema-path separator, so a field name never contains it.
        """
        return {variable.split("__")[0] for variable in self.get_variables()}

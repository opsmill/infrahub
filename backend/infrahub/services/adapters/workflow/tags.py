from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class HasFlowRunTags(Protocol):
    """A workflow parameter that provides tags for the flow run created with it."""

    @property
    def flow_run_tags(self) -> list[str]: ...


def resolve_tags(tags: list[str] | None, parameters: dict[str, Any]) -> list[str]:
    """Combine the explicit tags of a dispatch with the tags its parameters provide, without duplicates."""
    provided_tags = [
        tag for value in parameters.values() if isinstance(value, HasFlowRunTags) for tag in value.flow_run_tags
    ]
    return list(dict.fromkeys([*(tags or []), *provided_tags]))

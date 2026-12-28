from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .environment import PrefectEnvironment


class PluginState:
    """What the plugin did in this process, or nothing when it did not run."""

    def __init__(self) -> None:
        self.environment: PrefectEnvironment | None = None


STATE = PluginState()

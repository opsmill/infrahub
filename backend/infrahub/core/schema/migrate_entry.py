from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from infrahub.core.constants import NAME_REGEX, NAMESPACE_REGEX, NODE_NAME_REGEX


class KindMigrateEntry(BaseModel):
    """A previous name or namespace of a node or generic, matched against the stored schema at load time."""

    # Frozen so that entries are hashable: the lists that two files give are sorted and compared in a set.
    # An unknown key, such as a misspelt field, would otherwise be dropped and the rename looked up under the wrong name.
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str | None = Field(
        default=None,
        description="Previous name of the node or generic; defaults to the current name when not set.",
        pattern=NODE_NAME_REGEX,
    )
    namespace: str | None = Field(
        default=None,
        description="Previous namespace of the node or generic; defaults to the current namespace when not set.",
        pattern=NAMESPACE_REGEX,
    )

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, KindMigrateEntry):
            return NotImplemented
        return (self.namespace or "", self.name or "") < (other.namespace or "", other.name or "")


class ElementMigrateEntry(BaseModel):
    """A previous name of an attribute or relationship, matched against the stored schema at load time."""

    # Frozen so that entries are hashable: the lists that two files give are sorted and compared in a set.
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(description="Previous name of the attribute or relationship.", pattern=NAME_REGEX)

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, ElementMigrateEntry):
            return NotImplemented
        return self.name < other.name

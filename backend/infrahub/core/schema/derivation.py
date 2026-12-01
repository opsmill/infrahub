from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from infrahub.core.constants import SchemaPathType

if TYPE_CHECKING:
    from collections.abc import Iterable

# The only list properties of a kind whose entries a reference can name one by one.
UNIQUENESS_CONSTRAINTS_PROPERTY = "uniqueness_constraints"
INHERIT_FROM_PROPERTY = "inherit_from"


@dataclass(frozen=True)
class SchemaValueRef:
    """The address of one value of a schema, with the names that the schema holds after a load.

    Raises:
        ValueError: When the fields do not form a kind, an element, a property of either, or an entry
            of a list property of a kind.

    """

    kind: str
    path_type: SchemaPathType
    element_name: str | None = None
    property_name: str | None = None
    """Dotted when nested, such as `parameters.regex`."""

    entry: str | None = None
    """One entry of a list property of the kind; not set when the reference names the whole list."""

    def __post_init__(self) -> None:
        if self.path_type == SchemaPathType.NODE and self.element_name is not None:
            raise ValueError(f"A reference to the kind {self.kind!r} names no element")
        if self.path_type != SchemaPathType.NODE and self.element_name is None:
            raise ValueError(f"A reference of the type {self.path_type.value!r} names an element")
        if self.entry is not None and (self.path_type != SchemaPathType.NODE or self.property_name is None):
            raise ValueError("Only a reference to a list property of a kind names an entry")


@dataclass(frozen=True)
class SchemaDerivation:
    """A value that a step of schema processing wrote, and the values that it read to calculate it.

    Raises:
        ValueError: When no source is given.

    """

    derived: SchemaValueRef
    sources: tuple[SchemaValueRef, ...]

    def __post_init__(self) -> None:
        if not self.sources:
            raise ValueError("A derivation names at least one source")


def uniqueness_constraint_entry(paths: Iterable[str]) -> str:
    """Return the entry text of one uniqueness constraint, the same for its paths in any order."""
    return ",".join(sorted(paths))


def inherit_from_entry(generic_kind: str) -> str:
    """Return the entry text of one generic in the list of generics that a kind inherits from."""
    return generic_kind

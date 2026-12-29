from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from infrahub.core.query import CypherValue


def record_properties(value: CypherValue, label: str) -> Mapping[str, CypherValue]:
    if not isinstance(value, dict):
        raise ValueError(f"The column {label} does not hold the properties of a record")
    return value


def record_property_list(value: CypherValue, label: str) -> tuple[Mapping[str, CypherValue], ...]:
    if not isinstance(value, list):
        raise ValueError(f"The column {label} does not hold a list of records")
    return tuple(record_properties(value=item, label=label) for item in value)

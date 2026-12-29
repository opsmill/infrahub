from __future__ import annotations

from typing import TYPE_CHECKING

from infrahub.core.schema import SchemaWarning, SchemaWarningKind, SchemaWarningType

if TYPE_CHECKING:
    from infrahub_sdk.schema.validate import SchemaValidationWarningDetail


def read_only_field_warnings(details: list[SchemaValidationWarningDetail]) -> list[SchemaWarning]:
    """Aggregate read-only field findings into one warning per field name.

    A payload read back from the schema API repeats the same read-only field on every node and
    attribute it contains, so grouping by field name keeps the response proportional to the number
    of distinct offending fields rather than to the size of the schema.
    """
    grouped: dict[str, list[SchemaWarningKind]] = {}
    for detail in details:
        kinds = grouped.setdefault(detail.name, [])
        if detail.kind is None:
            continue
        kind = SchemaWarningKind(kind=detail.kind, field=detail.element)
        if kind not in kinds:
            kinds.append(kind)

    return [
        SchemaWarning(
            type=SchemaWarningType.DEPRECATION,
            kinds=kinds,
            message=f"'{name}' is a read-only field, the submitted value is ignored",
        )
        for name, kinds in grouped.items()
    ]

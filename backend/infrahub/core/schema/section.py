from __future__ import annotations

from pydantic import Field

from infrahub.core.constants import (
    DEFAULT_KIND_MAX_LENGTH,
    DEFAULT_KIND_MIN_LENGTH,
    DETAILS_SECTION_LABEL,
    DETAILS_SECTION_NAME,
    DETAILS_SECTION_ORDER_WEIGHT,
    NAME_REGEX,
)
from infrahub.core.models import HashableModel


class SectionSchema(HashableModel):
    name: str = Field(..., pattern=NAME_REGEX, min_length=DEFAULT_KIND_MIN_LENGTH, max_length=DEFAULT_KIND_MAX_LENGTH)
    label: str
    description: str | None = None
    order_weight: int | None = None
    collapsible: bool = True
    collapsed: bool = False
    inherited: bool = False
    builtin: bool = False

    _sort_by: list[str] = ["name"]


def build_details_section() -> SectionSchema:
    """Return the Details section that Infrahub provides on every kind, for the fields left in `details`."""
    return SectionSchema(
        name=DETAILS_SECTION_NAME,
        label=DETAILS_SECTION_LABEL,
        order_weight=DETAILS_SECTION_ORDER_WEIGHT,
        collapsible=False,
        builtin=True,
    )

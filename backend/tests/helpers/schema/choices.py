from __future__ import annotations

from typing import TYPE_CHECKING, Any

from infrahub.core import registry
from infrahub.core.constants import BranchSupportType
from infrahub.core.schema import SchemaRoot

if TYPE_CHECKING:
    from infrahub.core.branch import Branch


def do_choices_schema(branch: Branch) -> None:
    """Register the generic and the nodes with dropdown and enum attributes that the schema mutation tests change."""
    schema_data: dict[str, Any] = {
        "generics": [
            {
                "name": "Choice",
                "namespace": "Base",
                "default_filter": "name__value",
                "display_label": "{{ name__value }} {{ color__value }}",
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "color", "kind": "Text", "enum": ["red", "green", "blue"], "optional": True},
                    {"name": "measuring_system", "kind": "Text", "enum": ["metric"], "optional": True},
                    {"name": "description", "kind": "Text", "optional": True},
                    {
                        "name": "section",
                        "kind": "Dropdown",
                        "optional": True,
                        "choices": [
                            {"name": "backend", "label": "Backend", "color": ""},
                            {"name": "frontend", "label": "Frontend", "color": "#0000ff"},
                        ],
                    },
                ],
            },
        ],
        "nodes": [
            {
                "name": "Choice",
                "namespace": "Test",
                "default_filter": "name__value",
                "display_label": "{{ name__value }} {{ color__value }}",
                "branch": BranchSupportType.AWARE.value,
                "attributes": [
                    {"name": "status", "kind": "Text", "enum": ["active", "passive"]},
                    {"name": "comment", "kind": "Text", "optional": True},
                    {
                        "name": "temperature_scale",
                        "kind": "Dropdown",
                        "optional": True,
                        "choices": [{"name": "celsius", "label": "Celsius"}],
                    },
                ],
                "inherit_from": ["BaseChoice"],
            },
        ],
    }

    schema = SchemaRoot(**schema_data)
    registry.schema.register_schema(schema=schema, branch=branch.name)

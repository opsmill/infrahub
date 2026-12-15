"""sc-derived-migrations: a generic inherited by 12 kinds, then attributes added to generics (DERIVED migrations)."""

import copy

from lib import create, find_kind, load, main_schema

BRANCH = "sc-derived-migrations"
KINDS = [
    "Server",
    "Switch",
    "Router",
    "Firewall",
    "LoadBalancer",
    "Storage",
    "Pdu",
    "Ups",
    "ConsoleServer",
    "AccessPoint",
    "Camera",
    "Sensor",
]

generic = {
    "name": "Equipment",
    "namespace": "Asset",
    "description": "Physical equipment tracked in the inventory",
    "label": "Equipment",
    "human_friendly_id": ["name__value"],
    "display_label": "{{ name__value }}",
    "attributes": [
        {"name": "name", "kind": "Text", "unique": True},
        {"name": "model", "kind": "Text", "optional": True},
    ],
}
nodes = [
    {
        "name": kind,
        "namespace": "Asset",
        "inherit_from": ["AssetEquipment"],
        "label": kind,
        "description": f"{kind} equipment",
        "display_label": "{{ name__value }}",
        "human_friendly_id": ["name__value"],
    }
    for kind in KINDS
]
print("load 1: add the generic and its 12 kinds")
load(BRANCH, {"version": "1.0", "generics": [generic], "nodes": nodes})

for kind in KINDS:
    for index in range(3):
        create(
            f"Asset{kind}",
            {"name": {"value": f"{kind.lower()}-{index}"}, "model": {"value": f"M{index}"}},
            branch=BRANCH,
        )

print("load 2: add attributes to AssetEquipment and LocationGeneric")
generic2 = copy.deepcopy(generic)
generic2["attributes"].append(
    {"name": "purchase_date", "kind": "Text", "optional": True, "description": "Date of purchase"}
)
generic2["attributes"].append(
    {
        "name": "lifecycle",
        "kind": "Text",
        "optional": True,
        "default_value": "in_service",
        "description": "Lifecycle stage",
    }
)
location_generic = find_kind(main_schema(), "LocationGeneric")
location_generic["attributes"].append(
    {"name": "external_id", "kind": "Text", "optional": True, "description": "ID in the facility management system"}
)
load(BRANCH, {"version": "1.0", "generics": [generic2, location_generic]})

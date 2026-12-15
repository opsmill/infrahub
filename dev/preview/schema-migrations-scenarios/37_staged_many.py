"""sc-staged-many: load a generic with 12 inheriting kinds and nodes, then stage over 50 operations on them."""

from lib import create, export_schema, find_attr, find_kind, load, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-many"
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
load(BRANCH, {"version": "1.0", "generics": [generic], "nodes": nodes})
for kind in KINDS:
    for index in range(3):
        create(
            f"Asset{kind}",
            {"name": {"value": f"{kind.lower()}-{index}"}, "model": {"value": f"M{index}"}},
            branch=BRANCH,
        )

schema = only(export_schema(BRANCH), "AssetEquipment", *[f"Asset{kind}" for kind in KINDS])
equipment = find_kind(schema, "AssetEquipment")
equipment["attributes"] += [
    {"name": "purchase_date", "kind": "Text", "optional": True, "description": "Date of purchase"},
    {"name": "lifecycle", "kind": "Text", "default_value": "in_service", "description": "Lifecycle stage"},
    {"name": "warranty_end", "kind": "Text", "optional": True, "description": "End of the warranty"},
]
find_attr(schema, "AssetEquipment", "model")["label"] = "Model number"
find_attr(schema, "AssetEquipment", "model")["description"] = "Model number from the manufacturer"
for kind in KINDS:
    node = find_kind(schema, f"Asset{kind}")
    node["description"] = f"{kind} equipment in the data centre"
    node["label"] = f"{kind} (asset)"
    node["icon"] = "mdi:server-network"
    node["include_in_menu"] = False
stage(BRANCH, schema)
wait_impact(BRANCH)
summarize_staged(BRANCH)

"""Schema change on main before the branches are created: a unique Rack attribute and a kind to remove later."""

from lib import add_attr, base_schema, create, ids_by_name, load, update

schema = base_schema()
add_attr(
    schema,
    "LocationRack",
    {
        "name": "inventory_code",
        "kind": "Text",
        "unique": True,
        "optional": True,
        "description": "Code of the rack in the inventory system",
    },
)
schema["nodes"].append(
    {
        "name": "LegacyAsset",
        "namespace": "Testing",
        "description": "Assets imported from the old inventory",
        "label": "Legacy asset",
        "display_label": "{{ name__value }}",
        "human_friendly_id": ["name__value"],
        "attributes": [
            {"name": "name", "kind": "Text", "unique": True},
            {"name": "imported_at", "kind": "DateTime", "optional": True},
        ],
        "relationships": [
            {"name": "site", "peer": "LocationSite", "cardinality": "one", "optional": True, "kind": "Attribute"}
        ],
    }
)
load("main", schema)

racks = ids_by_name("LocationRack")
for index, name in enumerate(sorted(racks)[:20]):
    update("LocationRack", {"id": racks[name], "inventory_code": {"value": f"INV-{index:03d}"}})
sites = ids_by_name("LocationSite")
for index in range(8):
    create("TestingLegacyAsset", {"name": {"value": f"legacy-{index}"}, "site": {"id": sites["par1"]}})
print("done")

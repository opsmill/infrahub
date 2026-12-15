"""sc-many-operations, second load: rename the kind DcimPowerFeed to DcimPowerSupply by its ID (partial file)."""

from lib import create, ids_by_name, load, schema_ids

BRANCH = "sc-many-operations"
racks = ids_by_name("LocationRack", branch=BRANCH)
for index, name in enumerate(sorted(racks)[:6]):
    create(
        "DcimPowerFeed",
        {"name": {"value": f"pf-{index}"}, "voltage": {"value": 230}, "rack": {"id": racks[name]}},
        branch=BRANCH,
    )

ids = schema_ids(BRANCH)["DcimPowerFeed"]
load(
    BRANCH,
    {
        "version": "1.0",
        "nodes": [
            {
                "id": ids["id"],
                "name": "PowerSupply",
                "namespace": "Dcim",
                "description": "A power feed that supplies a rack",
                "label": "Power supply",
                "icon": "mdi:power-plug",
                "display_label": "{{ name__value }}",
                "human_friendly_id": ["name__value"],
                "attributes": [
                    {"name": "name", "kind": "Text", "unique": True},
                    {"name": "voltage", "kind": "Number", "optional": True},
                    {"name": "amperage", "kind": "Number", "optional": True},
                    {
                        "name": "phase",
                        "kind": "Dropdown",
                        "optional": True,
                        "choices": [{"name": "single"}, {"name": "three"}],
                    },
                ],
                "relationships": [
                    {
                        "name": "rack",
                        "peer": "LocationRack",
                        "cardinality": "one",
                        "optional": True,
                        "kind": "Attribute",
                    }
                ],
            }
        ],
    },
)

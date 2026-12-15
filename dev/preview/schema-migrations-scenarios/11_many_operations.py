"""sc-many-operations: one load with many operation types, over 50 operations."""

from lib import add_attr, find_attr, find_kind, find_rel, load, main_schema, schema_ids

BRANCH = "sc-many-operations"
ids = schema_ids(BRANCH)
schema = main_schema()

# Add a kind.
schema["nodes"].append(
    {
        "name": "PowerFeed",
        "namespace": "Dcim",
        "description": "A power feed that supplies a rack",
        "label": "Power feed",
        "icon": "mdi:power-plug",
        "display_label": "{{ name__value }}",
        "human_friendly_id": ["name__value"],
        "attributes": [
            {"name": "name", "kind": "Text", "unique": True},
            {"name": "voltage", "kind": "Number", "optional": True},
            {"name": "amperage", "kind": "Number", "optional": True},
            {"name": "phase", "kind": "Dropdown", "optional": True, "choices": [{"name": "single"}, {"name": "three"}]},
        ],
        "relationships": [
            {"name": "rack", "peer": "LocationRack", "cardinality": "one", "optional": True, "kind": "Attribute"}
        ],
    }
)

# Remove a kind.
legacy = next(node for node in schema["nodes"] if node["namespace"] + node["name"] == "TestingLegacyAsset")
legacy["state"] = "absent"

# Add attributes to existing kinds.
new_attributes = {
    "LocationSite": ["facility_code", "postal_code", "region_code", "latitude_text", "longitude_text"],
    "LocationRack": ["power_budget", "airflow", "location_in_room", "owner_team"],
    "InfraDevice": ["firmware", "rack_unit", "warranty_end", "support_contract"],
    "OrganizationTenant": ["account_number", "billing_contact"],
}
for kind, names in new_attributes.items():
    for name in names:
        add_attr(
            schema,
            kind,
            {
                "name": name,
                "kind": "Text",
                "optional": True,
                "description": f"{name.replace('_', ' ').capitalize()} of the {kind}",
            },
        )

# Optional to mandatory with a default value.
status = find_attr(schema, "InfraDevice", "status")
status["optional"] = False
status["default_value"] = "active"
height = find_attr(schema, "LocationRack", "height")
height["default_value"] = "42U"

# Labels and descriptions of existing attributes.
for kind, name in [
    ("LocationSite", "city"),
    ("LocationSite", "contact"),
    ("LocationRack", "facility_id"),
    ("LocationRack", "asset_tag"),
    ("LocationRack", "serial_number"),
    ("LocationRack", "inventory_code"),
    ("InfraDevice", "type"),
    ("InfraDevice", "description"),
    ("InfraDevice", "role"),
    ("InfraVLAN", "description"),
    ("InfraVLAN", "vlan_id"),
]:
    attribute = find_attr(schema, kind, name)
    attribute["label"] = name.replace("_", " ").title() + " (edited)"
    attribute["description"] = f"Edited description of {name}"

# Node properties.
for kind in ["LocationSite", "LocationRack", "InfraDevice", "OrganizationTenant", "InfraVLAN", "InfraPlatform"]:
    node = find_kind(schema, kind)
    node["description"] = f"{node.get('description', kind)} Edited."
    node["label"] = (node.get("label") or node["name"]) + " (edited)"
find_kind(schema, "LocationSite")["icon"] = "mdi:office-building"

# Rename an attribute by its ID.
address = find_attr(schema, "LocationSite", "address")
address["id"] = ids["LocationSite"]["attributes"]["address"]
address["name"] = "street_address"

# Remove an attribute.
find_attr(schema, "InfraDevice", "description")["state"] = "absent"

# Add and remove a relationship.
find_kind(schema, "LocationSite")["relationships"].append(
    {"name": "tenant", "peer": "OrganizationTenant", "cardinality": "one", "optional": True, "kind": "Attribute"}
)
find_rel(schema, "LocationRack", "tags")["state"] = "absent"

load(BRANCH, schema)

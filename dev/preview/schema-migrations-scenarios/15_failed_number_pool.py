"""sc-failed, third load: a NumberPool attribute scoped by site whose range (1-2) is smaller than the 3 racks of each site, so its migration fails."""

from lib import add_attr, find_attr, find_kind, load, main_schema, schema_ids

BRANCH = "sc-failed"
ids = schema_ids(BRANCH)
schema = main_schema()
# Keep the state of the two applied loads.
find_attr(schema, "LocationRack", "facility_id")["description"] = "ID of the rack in the facility"
find_kind(schema, "LocationRack")["description"] = "A physical equipment rack (edited before the failed load)"
asset_tag = find_attr(schema, "LocationRack", "asset_tag")
asset_tag["id"] = ids["LocationRack"]["attributes"]["asset_number"]
asset_tag["name"] = "asset_number"
asset_tag["kind"] = "TextArea"
find_attr(schema, "LocationSite", "contact")["description"] = "Contact of the site (same load as the failing rename)"
# The failing change, with other operations around it.
add_attr(
    schema,
    "LocationRack",
    {
        "name": "slot_number",
        "kind": "NumberPool",
        "read_only": True,
        "description": "Slot allocated from a pool scoped by site, too small for the 3 racks of each site",
        "parameters": {"allocation_scope": ["site"], "ranges": [{"start": 1, "end": 2}]},
    },
)
add_attr(schema, "LocationSite", {"name": "badge_policy", "kind": "Text", "optional": True})
add_attr(schema, "InfraDevice", {"name": "os_version", "kind": "Text", "optional": True})
find_attr(schema, "LocationSite", "city")["description"] = "City of the site (failed load)"
find_attr(schema, "LocationRack", "serial_number")["state"] = "absent"
load(BRANCH, schema, check=False)

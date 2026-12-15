"""sc-failed: an applied load, then a load whose migrations fail (rename and kind change of one attribute in one load)."""

from lib import find_attr, find_kind, load, main_schema, schema_ids

BRANCH = "sc-failed"
schema = main_schema()
find_attr(schema, "LocationRack", "facility_id")["description"] = "ID of the rack in the facility"
find_kind(schema, "LocationRack")["description"] = "A physical equipment rack (edited before the failed load)"
print("load 1: applied")
load(BRANCH, schema)

ids = schema_ids(BRANCH)
schema = main_schema()
find_attr(schema, "LocationRack", "facility_id")["description"] = "ID of the rack in the facility"
find_kind(schema, "LocationRack")["description"] = "A physical equipment rack (edited before the failed load)"
asset_tag = find_attr(schema, "LocationRack", "asset_tag")
asset_tag["id"] = ids["LocationRack"]["attributes"]["asset_tag"]
asset_tag["name"] = "asset_number"
asset_tag["kind"] = "TextArea"
find_attr(schema, "LocationSite", "contact")["description"] = "Contact of the site (same load as the failing rename)"
print("load 2: rename and kind change of one attribute, expected to fail")
load(BRANCH, schema, check=False)

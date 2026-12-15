"""sc-staged-invalid: stage, then load conflicting changes with force and recalculate, so operations no longer fit."""

from lib import export_schema, find_attr, find_kind, gql, load, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-invalid"
schema = only(export_schema(BRANCH), "LocationSite", "LocationRack")
find_attr(schema, "LocationSite", "city")["description"] = "City of the site (staged)"
find_attr(schema, "LocationRack", "serial_number")["label"] = "Serial (staged)"
find_kind(schema, "LocationSite")["attributes"].append(
    {"name": "region", "kind": "Text", "optional": True, "description": "Region (staged)"}
)
find_attr(schema, "LocationRack", "height")["description"] = "Height in rack units (staged, still valid)"
stage(BRANCH, schema)
wait_impact(BRANCH)

direct = only(export_schema(BRANCH), "LocationSite", "LocationRack")
find_attr(direct, "LocationSite", "city")["description"] = "City of the site (changed directly)"  # value_changed
find_attr(direct, "LocationRack", "serial_number")["state"] = "absent"  # element_removed
find_kind(direct, "LocationSite")["attributes"].append(
    {"name": "region", "kind": "Text", "optional": True}
)  # element_exists
load(BRANCH, direct, force=True)
print(gql("mutation { SchemaChangeStagedImpactCalculate { ok task { id } } }", branch=BRANCH))
wait_impact(BRANCH)
summarize_staged(BRANCH)

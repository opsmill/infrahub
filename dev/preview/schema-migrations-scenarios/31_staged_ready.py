"""sc-staged-ready: stage changes to LocationRack whose impact passes, with migrations on the 36 racks."""

from lib import export_schema, find_attr, find_kind, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-ready"
schema = only(export_schema(BRANCH), "LocationRack", "LocationSite")
rack = find_kind(schema, "LocationRack")
rack["attributes"].append(
    {"name": "power_kw", "kind": "Number", "optional": True, "description": "Power budget of the rack in kW"}
)
rack["attributes"].append({"name": "cooling", "kind": "Text", "default_value": "air", "description": "Cooling method"})
rack["description"] = "A physical equipment rack in a site"
find_attr(schema, "LocationRack", "height")["label"] = "Height (U)"
find_kind(schema, "LocationSite")["attributes"].append({"name": "floor_count", "kind": "Number", "optional": True})
stage(BRANCH, schema)
wait_impact(BRANCH)
summarize_staged(BRANCH)

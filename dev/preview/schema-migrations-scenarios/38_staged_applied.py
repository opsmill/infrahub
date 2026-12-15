"""sc-staged-applied: stage a change that passes, then apply it."""

from lib import apply_staged, export_schema, find_attr, find_kind, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-applied"
schema = only(export_schema(BRANCH), "OrganizationTenant", "LocationRack")
find_kind(schema, "OrganizationTenant").setdefault("attributes", []).append(
    {"name": "segment", "kind": "Text", "optional": True, "description": "Market segment"}
)
find_kind(schema, "LocationRack")["attributes"].append(
    {"name": "cooling", "kind": "Text", "default_value": "air", "description": "Cooling method"}
)
find_attr(schema, "LocationRack", "height")["label"] = "Height (U)"
stage(BRANCH, schema)
wait_impact(BRANCH)
summarize_staged(BRANCH)
apply_staged(BRANCH)

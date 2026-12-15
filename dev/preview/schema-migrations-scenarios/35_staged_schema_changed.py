"""sc-staged-schema-changed: stage, wait for the impact, then load an unrelated schema change with force so out_of_date is true."""

from lib import export_schema, find_kind, load, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-schema-changed"
schema = only(export_schema(BRANCH), "LocationRack")
find_kind(schema, "LocationRack")["attributes"].append(
    {"name": "row", "kind": "Text", "optional": True, "description": "Row of the rack in the room"}
)
stage(BRANCH, schema)
wait_impact(BRANCH)
tenant = only(export_schema(BRANCH), "OrganizationTenant")
find_kind(tenant, "OrganizationTenant").setdefault("attributes", []).append(
    {"name": "account_manager", "kind": "Text", "optional": True}
)
load(BRANCH, tenant, force=True)
summarize_staged(BRANCH)

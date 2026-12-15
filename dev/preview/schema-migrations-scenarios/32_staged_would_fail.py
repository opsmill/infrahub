"""sc-staged-would-fail: stage changes whose validations fail on existing nodes."""

from lib import export_schema, find_attr, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-would-fail"
schema = only(export_schema(BRANCH), "LocationSite", "LocationRack", "InfraDevice")
find_attr(schema, "LocationSite", "city")["optional"] = False  # 3 sites have no city
find_attr(schema, "LocationRack", "asset_tag")["optional"] = False  # most racks have no asset tag
find_attr(schema, "InfraDevice", "type")["unique"] = True  # every device type is shared
find_attr(schema, "LocationSite", "contact")["description"] = "Person to call at the site"
stage(BRANCH, schema)
wait_impact(BRANCH)
summarize_staged(BRANCH)

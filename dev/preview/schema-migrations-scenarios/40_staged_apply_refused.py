"""sc-staged-apply-refused: stage a change that would fail, then apply it: the apply is refused."""

from lib import apply_staged, export_schema, find_attr, only, stage, summarize_staged, wait_impact

BRANCH = "sc-staged-apply-refused"
schema = only(export_schema(BRANCH), "LocationSite")
find_attr(schema, "LocationSite", "city")["optional"] = False
find_attr(schema, "LocationSite", "address")["description"] = "Postal address of the site"
stage(BRANCH, schema)
wait_impact(BRANCH)
apply_staged(BRANCH)
summarize_staged(BRANCH)

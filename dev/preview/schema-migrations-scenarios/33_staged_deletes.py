"""sc-staged-deletes: tag some racks with tags that only the seed creates, then stage the removal of attributes, a relationship and a kind that hold data."""

from lib import (
    export_schema,
    find_attr,
    find_kind,
    find_rel,
    gql,
    ids_by_name,
    only,
    stage,
    summarize_staged,
    update,
    wait_impact,
)

BRANCH = "sc-staged-deletes"
tags = ids_by_name("BuiltinTag", branch=BRANCH)
racks = gql("{ LocationRack(limit: 6) { edges { node { id } } } }", branch=BRANCH)["data"]["LocationRack"]["edges"]
for edge in racks:
    update(
        "LocationRack", {"id": edge["node"]["id"], "tags": [{"id": tags["prod"]}, {"id": tags["lab"]}]}, branch=BRANCH
    )

schema = only(export_schema(BRANCH), "LocationSite", "LocationRack", "TestingLegacyAsset")
find_attr(schema, "LocationSite", "city")["state"] = "absent"  # main no longer holds address
find_attr(schema, "LocationRack", "asset_tag")["state"] = "absent"
find_attr(schema, "LocationRack", "serial_number")["state"] = "absent"
find_rel(schema, "LocationRack", "tags")["state"] = "absent"
find_kind(schema, "TestingLegacyAsset")["state"] = "absent"
stage(BRANCH, schema)
wait_impact(BRANCH)
summarize_staged(BRANCH)

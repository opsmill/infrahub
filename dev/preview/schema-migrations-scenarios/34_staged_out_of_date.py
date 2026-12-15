"""sc-staged-out-of-date: stage, wait for the impact, then change three seeded devices on the branch so data_changed is true."""

from lib import export_schema, find_attr, find_kind, gql, only, stage, summarize_staged, update, wait_impact

BRANCH = "sc-staged-out-of-date"
schema = only(export_schema(BRANCH), "InfraDevice")
find_kind(schema, "InfraDevice")["attributes"].append(
    {"name": "firmware", "kind": "Text", "optional": True, "description": "Running firmware version"}
)
find_attr(schema, "InfraDevice", "description")["label"] = "Notes"
stage(BRANCH, schema)
wait_impact(BRANCH)
devices = gql(
    '{ InfraDevice(name__values: ["ber1-dev1", "ber1-dev2", "chi1-dev1"]) { edges { node { id name { value } } } } }',
    branch=BRANCH,
)["data"]["InfraDevice"]["edges"]
for edge in devices:
    update(
        "InfraDevice",
        {
            "id": edge["node"]["id"],
            "description": {"value": f"Changed after the impact: {edge['node']['name']['value']}"},
        },
        branch=BRANCH,
    )
summarize_staged(BRANCH)

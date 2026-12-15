"""sc-merge-refused: give every device a distinct description on the branch, then make InfraDevice.description unique.

Making an existing optional attribute unique counts empty values as duplicates, so every device needs a value first.
Racks are not used: an update of a rack whose unique inventory_code is empty is refused.
"""

from lib import find_attr, find_kind, gql, load, main_schema, update

BRANCH = "sc-merge-refused"
devices = gql(
    "{ InfraDevice(limit: 100) { edges { node { id name { value } description { value } } } } }", branch=BRANCH
)
for edge in devices["data"]["InfraDevice"]["edges"]:
    node = edge["node"]
    if node["description"]["value"] is None:
        update(
            "InfraDevice",
            {"id": node["id"], "description": {"value": f"Device {node['name']['value']}"}},
            branch=BRANCH,
        )

schema = main_schema()
find_attr(schema, "InfraDevice", "description")["unique"] = True
load(BRANCH, {"version": "1.0", "nodes": [find_kind(schema, "InfraDevice")]})

"""Give every rack on main a distinct inventory_ref.

The final check of a merge validates the LocationRack uniqueness constraints that main's rename changed, and counts
empty values as duplicates, so every merge from a branch created before the rename failed while racks had none.
"""

from lib import gql, update

racks = gql("{ LocationRack(limit: 200) { edges { node { id name { value } inventory_ref { value } } } } }")
for index, edge in enumerate(racks["data"]["LocationRack"]["edges"]):
    node = edge["node"]
    if node["inventory_ref"]["value"] is None:
        update("LocationRack", {"id": node["id"], "inventory_ref": {"value": f"INV-5{index:02d}"}})
        print("set", node["name"]["value"])

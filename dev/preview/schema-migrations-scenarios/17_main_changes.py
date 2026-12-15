"""Changes on main after the branches exist, for the merge scenarios.

- sc-left-out: main removes LocationRack.facility_id and LocationSite.address, which the branch changed then removed.
  LocationSite.address rather than contact, because the demo data holds a contact on every site and none of them
  may lose it.
- sc-merge-refused: main creates two devices whose description duplicates one that the branch made unique.
- sc-merge-rolled-back: main sets inventory_code INV-900 on a rack, then renames inventory_code to inventory_ref.
"""

from lib import create, find_attr, ids_by_name, load, main_schema, schema_ids, update


def partial(schema: dict, *kinds: str) -> dict:
    return {
        "version": "1.0",
        "generics": [g for g in schema["generics"] if g["namespace"] + g["name"] in kinds],
        "nodes": [n for n in schema["nodes"] if n["namespace"] + n["name"] in kinds],
    }


racks = ids_by_name("LocationRack")
# Two new devices on main duplicate the description "Device 5", which sc-merge-refused makes unique.
sites = ids_by_name("LocationSite")
for name in ["lyo1-dev7", "lyo1-dev8"]:
    create(
        "InfraDevice",
        {
            "name": {"value": name},
            "type": {"value": "MX204"},
            "site": {"id": sites["lyo1"]},
            "description": {"value": "Device 5"},
        },
    )
# A rack without an inventory code gets INV-900, the value that the branch sc-merge-rolled-back gave to a new rack.
update("LocationRack", {"id": racks["van1-r3"], "inventory_code": {"value": "INV-900"}})

schema = main_schema()
find_attr(schema, "LocationRack", "facility_id")["state"] = "absent"
find_attr(schema, "LocationSite", "address")["state"] = "absent"
print("main load: remove facility_id and address")
load("main", partial(schema, "LocationRack", "LocationSite"))

ids = schema_ids("main")
for kind, name in [("LocationRack", "facility_id"), ("LocationSite", "address")]:
    node = next(n for n in schema["nodes"] if n["namespace"] + n["name"] == kind)
    node["attributes"] = [a for a in node["attributes"] if a["name"] != name]
inventory = find_attr(schema, "LocationRack", "inventory_code")
inventory["id"] = ids["LocationRack"]["attributes"]["inventory_code"]
inventory["name"] = "inventory_ref"
print("main load: rename inventory_code to inventory_ref")
load("main", partial(schema, "LocationRack", "LocationSite"))

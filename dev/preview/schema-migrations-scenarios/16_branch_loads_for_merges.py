"""Branch-side loads and data for the merge scenarios: sc-left-out, sc-merged, sc-merge-rolled-back (sc-merge-refused is in 19)."""

from lib import add_attr, create, find_attr, find_kind, ids_by_name, load, main_schema


def partial(schema: dict, *kinds: str) -> dict:
    """Keep only the given kinds of a full schema document, so other kinds are not sent again."""
    return {
        "version": "1.0",
        "generics": [g for g in schema["generics"] if g["namespace"] + g["name"] in kinds],
        "nodes": [n for n in schema["nodes"] if n["namespace"] + n["name"] in kinds],
    }


# sc-left-out: change two attributes, then remove them and add one; main removes the same two attributes later.
schema = main_schema()
find_attr(schema, "LocationRack", "facility_id")["label"] = "Facility reference"
find_attr(schema, "LocationSite", "address")["description"] = "Postal address used for deliveries"
print("sc-left-out load 1")
load("sc-left-out", partial(schema, "LocationRack", "LocationSite"))
find_attr(schema, "LocationRack", "facility_id")["state"] = "absent"
find_attr(schema, "LocationSite", "address")["state"] = "absent"
add_attr(
    schema,
    "LocationSite",
    {"name": "parking_spaces", "kind": "Number", "optional": True, "description": "Number of parking spaces"},
)
print("sc-left-out load 2")
load("sc-left-out", partial(schema, "LocationRack", "LocationSite"))

# sc-merged: three schema changes and some data.
schema = main_schema()
add_attr(
    schema,
    "OrganizationTenant",
    {"name": "website", "kind": "URL", "optional": True, "description": "Public website of the tenant"},
)
print("sc-merged load 1")
load("sc-merged", partial(schema, "OrganizationTenant"))
find_kind(schema, "InfraDevice")["description"] = "A network device managed by the operations team"
find_attr(schema, "InfraDevice", "type")["label"] = "Hardware model"
add_attr(
    schema,
    "InfraDevice",
    {"name": "serial", "kind": "Text", "optional": True, "description": "Serial number of the chassis"},
)
print("sc-merged load 2")
load("sc-merged", partial(schema, "OrganizationTenant", "InfraDevice"))
find_attr(schema, "LocationRack", "height")["description"] = "Height of the rack in rack units"
print("sc-merged load 3")
load("sc-merged", partial(schema, "OrganizationTenant", "InfraDevice", "LocationRack"))
create(
    "OrganizationTenant",
    {"name": {"value": "Umbrella"}, "website": {"value": "https://umbrella.example.com"}},
    branch="sc-merged",
)

# sc-merge-rolled-back: a new rack whose inventory_code duplicates a value that main sets, before main renames the attribute.
sites = ids_by_name("LocationSite", branch="sc-merge-rolled-back")
create(
    "LocationRack",
    {
        "name": {"value": "par1-r9"},
        "height": {"value": "42U"},
        "site": {"id": sites["par1"]},
        "parent": {"id": sites["par1"]},
        "inventory_code": {"value": "INV-900"},
    },
    branch="sc-merge-rolled-back",
)
print("done")

"""Seed main with locations, racks, devices and organizations so migrations touch real nodes.

Continents, countries, organizations and tags that already exist, such as those of the demo data, are reused, and racks
and devices go only into the sites created here.
"""

from lib import create, get_or_create, ids_by_name

BRANCH = "main"

continents = {name: get_or_create("LocationContinent", name) for name in ["Europe", "North America"]}
countries = {"France": "Europe", "Germany": "Europe", "United States": "North America", "Canada": "North America"}
country_ids = {
    name: get_or_create("LocationCountry", name, {"parent": {"id": continents[continent]}})
    for name, continent in countries.items()
}

sites = [
    ("par1", "France", "Paris", "1 rue de Rivoli"),
    ("par2", "France", "Paris", None),
    ("lyo1", "France", "Lyon", None),
    ("ber1", "Germany", "Berlin", "Unter den Linden 1"),
    ("fra1", "Germany", "Frankfurt", None),
    ("muc1", "Germany", None, None),
    ("nyc1", "United States", "New York", "5th Avenue"),
    ("sfo1", "United States", "San Francisco", None),
    ("chi1", "United States", None, None),
    ("tor1", "Canada", "Toronto", "Bay Street"),
    ("mtl1", "Canada", "Montreal", None),
    ("van1", "Canada", None, None),
]
site_ids: dict[str, str] = {}
for name, country, city, address in sites:
    data = {"name": {"value": name}, "parent": {"id": country_ids[country]}}
    if city:
        data["city"] = {"value": city}
    if address:
        data["address"] = {"value": address}
    site_ids[name] = create("LocationSite", data)

rack_number = 0
for site_name, site_id in sorted(site_ids.items()):
    for index in range(1, 4):
        rack_number += 1
        data = {
            "name": {"value": f"{site_name}-r{index}"},
            "height": {"value": "42U" if index != 3 else "48U"},
            "site": {"id": site_id},
            "parent": {"id": site_id},
            "status": {"value": "active" if index != 2 else "planned"},
        }
        if rack_number % 3 == 0:
            data["asset_tag"] = {"value": f"AT-{rack_number:04d}"}
        if rack_number % 4 == 0:
            data["serial_number"] = {"value": f"SN-{rack_number:05d}"}
        create("LocationRack", data)

roles = ["core", "edge", "leaf", "spine"]
device_number = 0
for site_name, site_id in sorted(site_ids.items()):
    for index in range(1, 3):
        device_number += 1
        data = {
            "name": {"value": f"{site_name}-dev{index}"},
            "type": {"value": "MX204" if index == 1 else "QFX5120"},
            "site": {"id": site_id},
            "role": {"value": roles[device_number % 4]},
        }
        if device_number % 2:
            data["status"] = {"value": "active"}
        if device_number % 5 == 0:
            data["description"] = {"value": f"Device {device_number}"}
        create("InfraDevice", data)

for kind, names in {
    "OrganizationManufacturer": ["Juniper", "Arista", "Cisco"],
    "OrganizationProvider": ["Lumen", "Zayo", "Cogent"],
    "OrganizationTenant": ["Acme", "Globex", "Initech"],
}.items():
    for name in names:
        get_or_create(kind, name)

for name in ["blue", "red", "green", "prod", "lab"]:
    get_or_create("BuiltinTag", name)

print("seeded", {k: len(ids_by_name(k)) for k in ["LocationSite", "LocationRack", "InfraDevice", "OrganizationTenant"]})

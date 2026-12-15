"""sc-long-history: 55 small sequential schema loads on one branch."""

import sys

from lib import add_attr, find_attr, find_kind, load, main_schema

BRANCH = "sc-long-history"
COUNT = 55
START = int(sys.argv[1]) if len(sys.argv) > 1 else 1
added: list[dict] = []
for number in range(1, COUNT + 1):
    schema = main_schema()
    find_kind(schema, "LocationSite")["description"] = f"A site within a country (revision {number})."
    if number % 5 == 0:
        added.append(
            {
                "name": f"note_{number:02d}",
                "kind": "Text",
                "optional": True,
                "description": f"Free note added by load {number}",
            }
        )
    for attribute in added:
        add_attr(schema, "LocationSite", dict(attribute))
    if number % 7 == 0:
        find_attr(schema, "LocationRack", "height")["description"] = f"Height of the rack (revision {number})"
    if number < START:
        continue
    print(f"load {number}", flush=True)
    load(BRANCH, schema)

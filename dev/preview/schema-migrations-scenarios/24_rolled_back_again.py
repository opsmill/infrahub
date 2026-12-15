"""sc-merge-rolled-back: add one schema change on the branch, then merge again.

Main's racks all hold an inventory_ref now (21_main_fill_inventory_ref.py), so the final check fails only on the
value INV-900, which the branch's new rack par1-r9 and main's rack van1-r3 both hold.
"""

import json

from lib import add_attr, find_kind, gql, load, main_schema

BRANCH = "sc-merge-rolled-back"
schema = main_schema()
add_attr(
    schema,
    "LocationSite",
    {"name": "loading_dock", "kind": "Boolean", "optional": True, "description": "Whether the site has a loading dock"},
)
load(BRANCH, {"version": "1.0", "nodes": [find_kind(schema, "LocationSite")]})
print(
    json.dumps(
        gql(
            'mutation { BranchMerge(data: {name: "sc-merge-rolled-back"}, wait_until_completion: true) { ok } }',
            check=False,
        )
    )[:1000]
)

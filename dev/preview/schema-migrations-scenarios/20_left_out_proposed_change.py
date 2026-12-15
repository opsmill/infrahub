"""sc-left-out: open a proposed change, list the conflicts of its diff, resolve each one, and print them.

Usage: python 20_left_out_proposed_change.py <BASE_BRANCH|DIFF_BRANCH|list>
"""

import json
import sys

from lib import gql

BRANCH = "sc-left-out"
CONFLICT = "conflict { uuid selected_branch base_branch_action base_branch_value diff_branch_action diff_branch_value }"

existing = gql('{ CoreProposedChange(source_branch__value: "sc-left-out") { edges { node { id } } } }')["data"][
    "CoreProposedChange"
]["edges"]
if existing:
    proposed_change_id = existing[0]["node"]["id"]
else:
    proposed_change_id = gql(
        'mutation { CoreProposedChangeCreate(data: {name: {value: "Merge sc-left-out"}, source_branch: {value: "sc-left-out"}, '
        'destination_branch: {value: "main"}, description: {value: "Both branches removed the same attributes."}}) { object { id } } }'
    )["data"]["CoreProposedChangeCreate"]["object"]["id"]
print("proposed change", proposed_change_id)

gql("mutation($b: String!) { DiffUpdate(data: {branch: $b}, wait_until_completion: true) { ok } }", {"b": BRANCH})
tree = gql(f"""{{ DiffTree(branch: "{BRANCH}") {{ num_conflicts nodes {{ kind label uuid {CONFLICT}
  attributes {{ name {CONFLICT} properties {{ property_type {CONFLICT} }} }}
  relationships {{ name elements {{ {CONFLICT} }} }} }} }} }}""")["data"]["DiffTree"]
print("conflicts", tree["num_conflicts"])
conflicts = []
for node in tree["nodes"]:
    for owner, item in (
        [("node", node)]
        + [(f"attr {a['name']}", a) for a in node["attributes"]]
        + [(f"attr {a['name']}.{p['property_type']}", p) for a in node["attributes"] for p in a["properties"] or []]
        + [(f"rel {r['name']}", e) for r in node["relationships"] for e in r["elements"]]
    ):
        if item.get("conflict"):
            conflicts.append(item["conflict"])
            print(node["kind"], node["label"], owner, json.dumps(item["conflict"]))

selection = sys.argv[1] if len(sys.argv) > 1 else "list"
if selection != "list":
    for conflict in conflicts:
        gql(
            "mutation($id: String!, $s: ConflictSelection!) { ResolveDiffConflict(data: {conflict_id: $id, selected_branch: $s}) { ok } }",
            {"id": conflict["uuid"], "s": selection},
        )
    print("resolved", len(conflicts), "conflicts with", selection)

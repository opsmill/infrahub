"""Merge the proposed change of sc-left-out (conflict resolved by 20), then merge sc-merged."""

import json

from lib import gql

proposed_change = gql('{ CoreProposedChange(source_branch__value: "sc-left-out") { edges { node { id } } } }')["data"][
    "CoreProposedChange"
]["edges"][0]["node"]["id"]
print("merge proposed change", proposed_change)
print(
    json.dumps(
        gql(
            "mutation($id: String!) { CoreProposedChangeMerge(data: {id: $id}, wait_until_completion: true) { ok } }",
            {"id": proposed_change},
            check=False,
        )
    )[:800]
)
print("merge sc-merged")
print(
    json.dumps(
        gql('mutation { BranchMerge(data: {name: "sc-merged"}, wait_until_completion: true) { ok } }', check=False)
    )[:800]
)

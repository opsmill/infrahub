"""Open a proposed change for sc-many-operations and leave it open."""

from lib import gql

existing = gql('{ CoreProposedChange(source_branch__value: "sc-many-operations") { edges { node { id } } } }')["data"][
    "CoreProposedChange"
]["edges"]
if not existing:
    created = gql(
        'mutation { CoreProposedChangeCreate(data: {name: {value: "Review the 57-operation schema change"}, '
        'source_branch: {value: "sc-many-operations"}, destination_branch: {value: "main"}, '
        'description: {value: "Open proposed change to view a large schema change."}}) { object { id } } }'
    )
    print(created["data"]["CoreProposedChangeCreate"]["object"]["id"])
else:
    print("exists", existing[0]["node"]["id"])

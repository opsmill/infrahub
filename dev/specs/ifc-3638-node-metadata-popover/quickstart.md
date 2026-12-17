# Quickstart: check the owners and sources of a node

## Prerequisites

- A local Infrahub that runs the backend of this branch, with the demo data. See
  `dev/guides/running-a-released-version.md` for running a second stack beside an existing one.
- The frontend of this branch: `cd frontend/app && pnpm dev`.
- The IDs of 2 account groups, a repository and a device, read in the UI or in GraphiQL.

## Set the data

Run these mutations in GraphiQL on the branch that you check. The inputs are those of the owners API
([contracts/get-node-metadata.graphql](contracts/get-node-metadata.graphql) shows what the popover reads).

```graphql
# 2 owners and 2 sources on a device
mutation {
  InfraDeviceUpdate(data: {
    id: "<device id>"
    node_metadata: {
      owners: [{ id: "<group 1 id>" }, { id: "<group 2 id>" }]
      sources: [{ id: "<repository id>" }, { id: "<group 1 id>" }]
    }
  }) { ok }
}

# No owner, on purpose
mutation {
  InfraDeviceUpdate(data: { id: "<device id>", node_metadata: { owners: [] } }) { ok }
}

# Back to nothing set: inherit, with nothing above the device
mutation {
  InfraDeviceUpdate(data: { id: "<device id>", node_metadata: { owners: null } }) { ok }
}
```

## Check in the UI

Open the details page of the device, then the info button in the header, after each mutation:

| Data | Owner row | Card of the owners | Source row |
| --- | --- | --- | --- |
| 2 owners, 2 sources | "2 owners" | "Set on this object", the 2 groups | "2 sources", which opens both |
| No owner | "No owner" | "Set on this object", no names | Unchanged |
| Nothing set | "-" | None | Unchanged |

Then check:

- A device that uses a profile with `target_owners` shows "Inherited from" and the badge of the profile.
- Deleting one of the 2 groups shows "2 owners", and the card ends with "1 deleted owner".
- The info button in the header of a branch shows only "Created" and "Updated".
- The headers of an IP prefix, an artifact, a number pool and an IP pool show the new popover.

## Run the tests

```bash
cd frontend/app && pnpm test src/entities/nodes/object
uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_details.py -s --pdb
```

The browser tests listed in [research.md](research.md), R12, must pass too.

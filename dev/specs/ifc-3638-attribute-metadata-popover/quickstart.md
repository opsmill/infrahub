# Quickstart: check the owners and sources of an attribute

## Prerequisites

- A local Infrahub that runs the backend of this branch, with the demo data. See
  `dev/guides/running-a-released-version.md` for running a second stack beside an existing one.
- The frontend of this branch: `cd frontend/app && pnpm dev`.
- The IDs of 2 account groups, a repository, a device, and a profile of the device's kind, read in the UI or in
  GraphiQL.

## Set the data

Run these mutations in GraphiQL on the branch that you check. The inputs are those of the attribute update input;
[contracts/attribute-metadata.graphql](contracts/attribute-metadata.graphql) shows what the details page reads.

```graphql
# 2 owners and a repository as source, set on the attribute
mutation {
  InfraDeviceUpdate(data: {
    id: "<device id>"
    description: {
      value: "Edge router"
      owners: [{ id: "<group 1 id>" }, { id: "<group 2 id>" }]
      sources: [{ id: "<repository id>" }]
    }
  }) { ok }
}

# No owner, on purpose
mutation {
  InfraDeviceUpdate(data: { id: "<device id>", description: { owners: [] } }) { ok }
}

# Inherit: the attribute takes the owners of its device, or of a profile
mutation {
  InfraDeviceUpdate(data: { id: "<device id>", description: { owners: null } }) { ok }
}
```

## Check in the UI

Open the details page of the device, then the info button beside Description, after each mutation:

| Data | Owner row | Card of the owners | Source row |
| --- | --- | --- | --- |
| 2 owners, a repository | "2 owners" | "Set directly", the 2 groups | The repository |
| No owner | "No owner" | "Set directly", no names | Unchanged |
| Inherit, device with owners | The device's owners | "Inherited from the object", no link | Unchanged |
| Inherit, nothing above | "-" | None | Unchanged |

Then check:

- The popover starts with "Description" and the Edit button, then "Updated", with the time, "by" and the account.
- An attribute that a profile sets shows "Inherited from" and the badge of the profile in the owner card when the
  profile gives owners, and the badge among the sources.
- An attribute whose value a number pool allocated lists the pool first among its sources.
- A read-only attribute, such as a computed one, shows its label and no Edit button.
- The info button of a relationship still shows today's rows, in a popover as wide as the attribute popover.

## Check the edit panel

Set 2 owners on the attribute as above, open its popover, select Edit, and save without a change. Then read the
attribute in GraphiQL:

```graphql
query {
  InfraDevice(ids: ["<device id>"]) {
    edges { node { description { ownership { origin owners { display_label } } } } }
  }
}
```

Report whether the 2 owners are still there. Repeat with an attribute that only inherits its owners. The code says
that the owners stay ([research.md](research.md), R10); this check on a running stack is not done yet.

## Run the tests

```bash
pnpm --dir frontend/app test src/entities/nodes/object
uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_metadata.py -s --pdb
```

# Quickstart: Owners and sources in the relationship metadata popover

How to check that the feature works. The data model is in [data-model.md](data-model.md) and the request in
[contracts/relationship-metadata.graphql](contracts/relationship-metadata.graphql).

## Automated checks

Run from `frontend/app`:

```bash
pnpm test src/entities/nodes/object src/shared/api/graphql
pnpm exec betterer ci
pnpm knip
```

Run from `frontend`:

```bash
pnpm exec biome ci .
```

Expected:
- The mapper tests cover a relationship with one peer, with several peers, and without peers.
- The row tests show one info button on a row with several peers, and the owner and source rows in the popover.

## Check on a running stack

Prerequisites: a stack of this branch, with the backend of the owners and sources feature.

1. Open the details page of a device that has a site, several tags, and no platform.
2. Open the info button of the "Site" row.
   - Expected: the label "Site", the owner row and the source row. No "Updated", "Updated at", "Update time" or "Is protected" row.
3. Set owners on "Site" through a profile of the device, then open the popover again and select the owner row.
   - Expected: "Inherited from" with the badge of the profile.
4. Hover the "Tags" row.
   - Expected: one info button for the row, none beside each tag, and no lock icon beside a tag.
5. Open the info button of the empty "Platform" row.
   - Expected: the owner row and the source row.
6. Open the details page of an object template whose attribute is filled from a number pool, and open the info
   button of that row.
   - Expected: the owners and the sources of the `_from_resource_pool` relationship that the row displays.
7. Open the popover of "Site" and select Edit.
   - Expected: today's edit panel opens.

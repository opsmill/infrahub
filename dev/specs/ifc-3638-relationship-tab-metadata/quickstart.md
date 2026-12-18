# Quickstart: Owners and sources of a relationship on its tab

How to check that the feature works. The data model is in [data-model.md](data-model.md) and the request in
[contracts/relationship-lineage.graphql](contracts/relationship-lineage.graphql).

## Automated checks

Run from `frontend/app`:

```bash
pnpm test src/entities/nodes/object
pnpm exec betterer ci
pnpm knip
```

Run from `frontend`:

```bash
pnpm exec biome ci .
```

Run from the repository root:

```bash
uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_relationships.py tests/e2e/objects/test_object_details.py -s --pdb
```

Expected:
- The tab tests find the link by its name with the count, and the info button by "View <label> metadata".
- The end-to-end tests that open "Devices 10" and "Interfaces15" pass unchanged.

## Check on a running stack

Prerequisites: a stack of this branch, with the backend of the owners and sources feature.

1. Open the details page of a device with interfaces.
2. Hover the "Interfaces" tab.
   - Expected: the count fades out, the info button takes its place, and no tab moves.
3. Open the info button.
   - Expected: a popover under the tab, aligned with its left edge, with "Interfaces", the owner row and the source
     row. No Edit button and no icon.
4. Set owners on "Interfaces" through a profile of the device, open the popover again and select the owner row.
   - Expected: "Inherited from" with the badge of the profile.
5. Move the pointer away while the popover of an inactive tab is open.
   - Expected: the tab keeps its hover look until the popover closes.
6. Press Tab until the focus reaches the info button of a tab.
   - Expected: the count fades out and the button shows.
7. Add a peer in the tab.
   - Expected: the count goes up by 1, and the popover still opens with its rows.
8. Open the details page of an IP prefix and hover one of its relationship tabs.
   - Expected: the blue count turns into the same info button, and the popover shows the same rows.
9. Open a repository and hover its "Objects" tab, then its "Tasks" tab.
   - Expected: no info button.
10. In the browser's network panel, set a slow network, reload, hover a tab and open its info button at once.
    - Expected: the label and a loading indicator, then the owner row and the source row.
11. In the browser's device toolbar, emulate a touch screen and view the tabs.
    - Expected: each tab shows its count and no info button.

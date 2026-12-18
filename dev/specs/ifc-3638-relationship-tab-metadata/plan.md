# Implementation Plan: Owners and sources of a relationship on its tab

**Branch**: `bab-relationship-tab-metadata-ifc-3638` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3638-relationship-tab-metadata/spec.md`

## Summary

Users view the owners and the sources of a relationship from its tab: when the tab is hovered, its count turns into
an info button, and the button opens the popover of the details card under the tab. Each relationship tab sends a
new request that returns its count with the owners and the sources, in place of the count request. The tab link
does not change: the button sits on top of its count, because a button cannot sit inside a link.

The change is in the frontend only. It is stacked on the relationship metadata popover (#12108), and reuses its
popover content, its types and its mapper.

## Technical Context

**Language/Version**: TypeScript 6

**Primary Dependencies**: React 19 with the React Compiler, TanStack Query, `@infrahub/ui` (React Aria), Tailwind
CSS 4, `json-to-graphql-query`. No new dependency.

**Storage**: N/A. The feature only reads data.

**Testing**: Vitest in browser mode for the request, the use case, the key and both tabs. pytest-playwright for one
check in `tests/e2e/objects/test_object_relationships.py` ([research.md](research.md), R9).

**Target Platform**: The browsers that the Infrahub frontend supports

**Project Type**: Web application, frontend part

**Performance Goals**: One request for each relationship tab, as today. The relationship open in the table sends 2,
the tab and the count of the table (R2).

**Constraints**: The tab never changes width. The popover has the width of the field popovers, 20 rem. The link of
each tab keeps its accessible name with the count (R7).

**Scale/Scope**: The relationship tabs of the details page of a node and of the IPAM details page

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result | Reason |
| --- | --- | --- |
| I. Schema-driven integrity | Pass | The request selects fields that the API already has. No generated file changes |
| II. Branch-safe by default | Pass | The request sends the branch and the date, and both are in its key (R4) |
| III. Type safety | Pass | Typed response and domain types, no `any`, no `as` |
| IV. Test discipline | Pass | Request, use case, key, both tabs, and one end-to-end check (R9) |
| V. Query performance | Pass | One request for each tab, as today. One more for the relationship open in the table (R2) |
| VI. Security | Pass | Read only. The API decides what a user can read |
| VII. Simplicity | Pass | One query stack after the node popover's. One tab component for the 2 tabs, no change to `shared/` |
| Quality gate 5, changelog | Exception | See Complexity Tracking |
| Documentation requirements | Exception | See Complexity Tracking |

**After the design**: Same result.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3638-relationship-tab-metadata/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── relationship-lineage.graphql
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

```text
frontend/app/src/
└── entities/nodes/object/
    ├── api/
    │   └── get-relationship-lineage-from-api.ts    # new: count, ownership and sources of one relationship
    ├── domain/
    │   ├── model/node-metadata.ts                  # changed: RelationshipLineage
    │   └── use-cases/get-relationship-lineage.ts   # new: maps the owners and sources with toDataLineage
    └── ui/
        ├── queries/
        │   ├── get-relationship-lineage.query.ts   # new: useGetRelationshipLineage
        │   └── object.query-keys.ts                # changed: relationshipLineage
        ├── metadata/
        │   ├── field-metadata-popover.tsx          # changed: exports FieldMetadataHeader
        │   └── relationship-metadata-tab.tsx       # new: LinkTab, count turns into info, popover under the tab
        ├── object-tabs.tsx                         # changed: RelationshipTab
        └── object-details/
            └── object-details-tab.tsx              # changed: the IPAM relationship tab
tests/e2e/objects/test_object_relationships.py      # changed: opens the popover of the Devices tab
```

Each new or changed request, use case, key and tab has its test file next to it (R9).

**Structure Decision**: Everything stays in `entities/nodes/object`, which owns both tab components, the popover
content and the lineage mapper. `shared/` does not change.

## Design

### Loading

- `getRelationshipLineageFromApi` asks for `count` and `dataLineageFragment` on the relationship field of the node
  ([contracts/relationship-lineage.graphql](contracts/relationship-lineage.graphql)).
- `getRelationshipLineage` throws when the node is not found, as the count use case does, and returns
  `{ count, ...toDataLineage(field) }`.
- `useGetRelationshipLineage` reads the branch and the date as `useGetRelationshipCount` does, with the key
  `objectQueryKeys.relationshipLineage` (R4).
- The relationship count query, the relationship table and the repository "Objects" tab do not change.

### Components

- `RelationshipMetadataTab` renders a box with the unchanged `LinkTab`, which holds the link content and the
  badge, the info button on top of the badge, and the popover, which hangs from the box (R5). It swaps the badge
  and the button as the prototype does (R6).
- `RelationshipTab` and the IPAM `ObjectDetailsTab` call `useGetRelationshipLineage` in place of
  `useGetRelationshipCount`, and render `RelationshipMetadataTab` with their own badge (grey, or blue with the icon
  of the peer kind on the IPAM tab). While the request is pending, the badge is the spinner of today (none on the
  IPAM tab), and there is no button (R8).

### Accessibility

- The link keeps its content, so it keeps its name with the count. The badge only fades out (R7).
- The info button is named "View <label> metadata".
- The button shows on keyboard focus inside the tab, as on hover.
- On a screen without hover, the button is hidden and the badge stays (FR-007).

## Order of work

1. Add `RelationshipLineage` and `RelationshipLineageResponse`.
2. Add the request, the use case, the key and the hook, with the request, use case and key tests.
3. Export `FieldMetadataHeader`, and add `RelationshipMetadataTab`.
4. Change `RelationshipTab`, with `object-details-tabs.test.tsx`.
5. Change the IPAM `ObjectDetailsTab`, with its new test.
6. Add the check in `test_object_relationships.py`.
7. Run the checks of [quickstart.md](quickstart.md).

## Risks

| Risk | What reduces it |
| --- | --- |
| The tab loses its hover look while the pointer is on the button, which covers the link | The box keeps the hover look of its link with one selector (R5). Check on a running stack (quickstart step 2) |
| The tab of the open relationship and the table show different counts for a moment after a change | Both keys start with `objectQueryKeys.all`, which the add and remove mutations invalidate together |
| The button is not centered on a wide count, such as 123 | It sits in a grid cell with an invisible copy of the badge, so it is centered on the count. Check on the IPAM details page (quickstart step 8) |
| The owners API changes its names before it merges | The mapper and the shared fragment are the only places that know them |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
| --- | --- | --- |
| No changelog entry in this pull request | One entry covers the whole feature when all its pull requests are in the feature branch | An entry for each pull request would describe parts that users cannot use alone |
| No user documentation in this pull request | The documentation of the feature covers owners as a whole | It would describe the popovers piece by piece |

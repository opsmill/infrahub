# Implementation Plan: Owners and sources in the relationship metadata popover

**Branch**: `bab-relationship-metadata-popover-ifc-3638` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3638-relationship-metadata-popover/spec.md`

## Summary

On the details page, users view the owners and the sources of a relationship in the info button of its row. The
request that asks for metadata also selects the owners and the sources of each relationship. The mapper turns them
into `LineageMetadata`, which the node and the attributes already use, and the relationship popover renders the owner
and source rows of the attribute popover. A row with several peers gets one info button for the whole row, in place
of one for each peer.

The change is in the frontend only. It is stacked on the attribute metadata popover (#12106), and reuses its rows,
its types and its mapper.

## Technical Context

**Language/Version**: TypeScript 6

**Primary Dependencies**: React 19 with the React Compiler, TanStack Query, `@infrahub/ui` (React Aria), Tailwind
CSS 4, `json-to-graphql-query`. No new dependency.

**Storage**: N/A. The feature only reads data.

**Testing**: Vitest in browser mode for the mapper, the request and the relationship rows. pytest-playwright for
`tests/e2e/`, which no test of this feature needs to change ([research.md](research.md), R8).

**Target Platform**: The browsers that the Infrahub frontend supports

**Project Type**: Web application, frontend part

**Performance Goals**: No added request. Every request that asks for metadata selects the owners and the sources of
each relationship it reads (R9).

**Constraints**: The popover keeps the width of the other field popovers, 20 rem.

**Scale/Scope**: The relationship rows of the details card on the details pages

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result | Reason |
| --- | --- | --- |
| I. Schema-driven integrity | Pass | The request selects fields that the API already has. No generated file changes by hand |
| II. Branch-safe by default | Pass | The details request keeps sending the branch and the date, and both are in its key |
| III. Type safety | Pass | The relationship types require `LineageMetadata`. The mapper narrows the fields that have owners with one type guard, with no `as` |
| IV. Test discipline | Pass | Mapper, request, row and display tests (R8) |
| V. Query performance | Pass, with a risk | No added request. The added fields reach the object form, the profiles and the template picker too (R9) |
| VI. Security | Pass | Read only. The API decides what a user can read |
| VII. Simplicity | Pass | Reuses the rows, the types and the mapper of the attribute popover |
| Quality gate 5, changelog | Exception | See Complexity Tracking |
| Documentation requirements | Exception | See Complexity Tracking |

**After the design**: Same result.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3638-relationship-metadata-popover/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── relationship-metadata.graphql
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

```text
frontend/app/src/
├── shared/api/graphql/
│   └── utils.ts                                # changed: withMetadata adds ownership and sources to relationships
└── entities/nodes/object/
    ├── api/
    │   ├── get-object-from-api.ts              # changed: response types of relationships
    │   └── node.mappers.ts                     # changed: maps the owners of relationships too
    ├── domain/
    │   └── model/node.ts                       # changed: edge type, LineageMetadata on relationships
    └── ui/
        ├── metadata/
        │   ├── relationship-properties-list.tsx # renamed from relationship-metadata-list.tsx
        │   └── relationship-metadata-list.tsx  # new: owners and sources of a relationship
        └── object-details/
            ├── object-profiles-groups-card.tsx # changed: uses RelationshipPropertiesList
            └── object-data-display/
                └── object-relationship-row.tsx # changed: new popover, one info button per row
```

Each changed mapper, request and row has its test file next to it (R8). The fixtures in `tests/fake/node.ts` and
the tests that build relationship data get `ownership` and `sources`.

**Structure Decision**: Everything stays in `entities/nodes/object`, which owns the details page and its popovers.

## Design

### Loading

- `addRelationshipsToRequest` adds `lineageMetadataFragment` next to `node` or next to `edges` when `withMetadata` is
  set, and keeps `properties` (R2). The selection is in
  [contracts/relationship-metadata.graphql](contracts/relationship-metadata.graphql).
- `NodeObjectWithMetadataResponse` takes the response types of relationships ([data-model.md](data-model.md)).
- `mapToNodeObjectWithMetadata` maps attributes as today, and maps `ownership` and `sources` of each relationship
  with `toLineageMetadata` (R4). `getObject` and `getObjectForEditing` already call it.
- `useGetObject` and its query key do not change.

### Components

- `RelationshipPropertiesList` is today's `RelationshipMetadataList` under a new name, with its prop `properties`.
  Only the Profiles and Groups card uses it (R5).
- `RelationshipMetadataList` takes a `LineageMetadata` and renders `LineageMetadataRows` in a `MetadataList`.
- `ObjectRelationshipRow` shows the owners and the sources of its `relationshipData` (R7):
  - With one peer, it keeps `FieldMetadata`, with the lock icon and the Edit button read from `properties`, and
    passes `RelationshipMetadataList` as content.
  - With several peers, it renders the peers without an info button or a lock icon. The row has one
    `FieldMetadataPopover` with the label of the relationship, revealed on hover of the row. A row without peers
    shows "-" and the same button (R6).

### Accessibility

- The info button keeps its name "View metadata" and its test ID, which the tests use.
- The rows stay a description list, and a row that opens a card stays a `Disclosure`, as in the attribute popover.

## Order of work

1. Add the edge type and `LineageMetadata` to the relationship types, the response types, and the mapper, with
   the mapper tests (R3, R4).
2. Add the owners and the sources to `addRelationshipsToRequest`, with its test (R2).
3. Update `tests/fake/node.ts` and the tests that build relationship data, so that the types compile.
4. Rename `RelationshipMetadataList` to `RelationshipPropertiesList`, with its test, and change the Profiles and Groups card.
5. Add the new `RelationshipMetadataList`, and change `ObjectRelationshipRow` for both cardinalities, with its tests
   (R6).
6. Run the checks of [quickstart.md](quickstart.md).

## Risks

| Risk | What reduces it |
| --- | --- |
| The object form and the template picker get slower with the added fields | Not measured. The backend batches the read. A separate request stays possible if a page is measured as slow |
| The page no longer shows that a peer comes from a profile | The backend team plans to add that profile to the sources of the relationship. The popover shows it then, with no change |
| The edit panel of a relationship with one peer edits link metadata that the popover no longer shows | Accepted until the next pull request, which replaces the edit panel |
| The owners API changes its names before it merges | The mapper and the shared fragment are the only places that know them |
| The backend branch rewrites its history when it updates | Move only the frontend commits with `git rebase --onto`, as for the rest of the stack |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
| --- | --- | --- |
| No changelog entry in this pull request | One entry covers the whole feature when all its pull requests are in the feature branch | An entry for each pull request would describe parts that users cannot use alone |
| No user documentation in this pull request | The documentation of the feature covers owners as a whole | It would describe popovers that change again when the relationship tabs get theirs |

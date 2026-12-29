# Implementation Plan: Owners and sources in the node metadata popover

**Branch**: `bab-node-metadata-popover-ifc-3638` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3638-node-metadata-popover/spec.md`

## Summary

Users view the owners of a node, where they come from, and its sources, in the info button of the header of its
details page. The popover keeps its single request, which also asks for the owners and the sources. A mapper turns
the response into one of three owner statuses, so the rows only render what they get. The layout follows the chosen
version of the prototype on the branch `bab-proto-lineage-filters`.

The change is in the frontend only. It is the second pull request of the stack on the owners API, after the
`FieldMetadata` refactor. The field popovers come in the next pull request and reuse the rows.

## Technical Context

**Language/Version**: TypeScript 6

**Primary Dependencies**: React 19 with the React Compiler, TanStack Query, `@infrahub/ui` (React Aria), Tailwind
CSS 4, `json-to-graphql-query`. No new dependency.

**Storage**: N/A. The feature only reads data.

**Testing**: Vitest in browser mode for the mapper and the popover. pytest-playwright for `tests/e2e/`.

**Target Platform**: The browsers that the Infrahub frontend supports

**Project Type**: Web application, frontend part

**Performance Goals**: No added request. The existing request of the popover asks for more fields.

**Constraints**: The popover has a fixed width of 20 rem, limited by the width of the screen, and scrolls when its
content is taller than the space available.

**Scale/Scope**: 1 popover, used by 6 page headers

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result | Reason |
| --- | --- | --- |
| I. Schema-driven integrity | Pass | The response type takes the metadata node and the origin from the generated types. No generated file changes by hand |
| II. Branch-safe by default | Pass | The query sends the branch and the date, and both are in its key, as today |
| III. Type safety | Pass | The mapper takes `NodeMetadataResponse`, written by hand ([research.md](research.md), R2). No `any`, `as` or `!` in new code |
| IV. Test discipline | Pass | Unit tests for the mapper, a component test for the popover, browser tests updated and one added |
| V. Query performance | Pass | One node by its ID. The API reads owners and sources with batch loaders |
| VI. Security | Pass | Read only. The API decides what a user can read |
| VII. Simplicity | Pass | The rows and the name component have several callers in this popover. No new dependency |
| Quality gate 5, changelog | Exception | See Complexity Tracking |
| Documentation requirements | Exception | See Complexity Tracking |

**After the design**: Same result. The component test mocks the GraphQL client, which the constitution allows for an
external HTTP API ([research.md](research.md), R12).

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3638-node-metadata-popover/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── get-node-metadata.graphql
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

```text
frontend/app/src/
├── shared/api/graphql/
│   └── fragments.ts                          # changed: nodeMetadataFragment adds owners and sources (lineageMetadataFragment)
├── entities/role-manager/domain/model/
│   └── account.ts                            # changed: SYSTEM_ACCOUNT_ID
└── entities/nodes/object/
    ├── api/
    │   ├── get-node-metadata-from-api.ts     # changed: types the response
    │   └── node-metadata.mappers.ts          # new: API response → NodeMetadata
    ├── domain/
    │   ├── model/node-metadata.ts            # new: UserTimestampMetadata, LineageMetadataNodes, Ownership, OwnershipOrigin, LineageMetadata, NodeMetadata
    │   ├── model/node.ts                     # changed: NodeMetadata moves to node-metadata.ts
    │   └── use-cases/get-node-metadata.ts    # changed: returns the mapped response
    └── ui/metadata/
        ├── node-metadata-popover.tsx         # changed: button, loading and error, rows in the same file
        ├── metadata-list.tsx                 # new: MetadataList, MetadataRow and its parts, MetadataCardLine
        ├── metadata-date-row.tsx             # new: Created and Updated
        ├── lineage-metadata-rows.tsx         # new: the owner and source rows, or nothing when ownership is null
        ├── owners-row.tsx                    # new: one case of Ownership at a time
        ├── sources-row.tsx                   # new
        ├── metadata-node-link.tsx            # new: icon and linked name, or the badge; the lines of a card
        ├── profile-template-badges.tsx                 # new: profile and template badges, from field-metadata-popover.tsx
        └── field-metadata-popover.tsx        # changed: uses profile-template-badges.tsx

tests/e2e/                                    # changed: the 5 tests listed in research.md, R12, and one new check
```

Each new or changed mapper and component has its `.test.ts` or `.test.tsx` file next to it, except the rows,
which the test of the popover covers.

**Structure Decision**: Everything stays in `entities/nodes/object`, which already owns the popover
([research.md](research.md), R1). The rows are separate files because the field popovers use them in the next pull
request.

## Design

### Loading

- `get-node-metadata-from-api.ts` builds the query for the kind, as today, with the selection in
  [contracts/get-node-metadata.graphql](contracts/get-node-metadata.graphql).
- `node-metadata.mappers.ts` takes `NodeMetadataResponse` and returns `NodeMetadata`, by the rules in
  [data-model.md](data-model.md). It is the only place that knows the API's shape of owners.
- The mapper keeps the owners and the sources in the order Infrahub returns them ([research.md](research.md), R7).
- `getNodeMetadata` calls the API, throws on an error as today, and returns the mapped response.
- `useGetNodeMetadata` and its query key do not change.

### Components

- `NodeMetadataPopover` renders the info button and the popover, as today, with the fixed width.
- In the same file, the content calls `useGetNodeMetadata`, shows the loading or the error state, then renders the
  rows. The display part is not exported.
- `MetadataRow` takes a label and its parts as children: `MetadataRowValue` for a value that opens nothing, or
  `MetadataRowTrigger` and `MetadataRowPanel` for a value that opens a card under the row. The cards are closed each
  time the popover opens, because the content mounts again.
- `OwnersRow` takes an `Ownership` and returns the row for its `status`, in a `switch`. The heading of the card comes
  from `origin.from`.
- `SourcesRow` takes the sources and the count of deleted ones.
- `LineageMetadataRows` takes a `LineageMetadata` and renders `OwnersRow` and `SourcesRow`, or nothing when `ownership` is
  null.
- `MetadataNodeLink` takes a `NodeCore`. It shows the badge for a profile or a template, else the icon of the kind
  and a link that truncates, with the full name in its `title`.
- The system account shows its name without a link, through `SYSTEM_ACCOUNT_ID`.

### Accessibility

- The rows are a description list.
- A row that opens a card is a `Disclosure`, which sets `aria-expanded` and `aria-controls` on its trigger.
- The info button keeps its name "View node metadata", which the browser tests use.

## Order of work

1. Add the types of the owners and the sources.
2. Add the owners and the sources to the shared selection, add the mapper and its tests, and change the
   use case.
3. Extract the badges, then add the rows and the name component.
4. Change the popover and rewrite its component test: user stories 1 and 2.
5. Cover "No owner", nothing set, deleted owners, sources and origins: user story 3.
6. Update the browser tests and add the check of 2 owners.

## Risks

| Risk | What reduces it |
| --- | --- |
| The owners API changes its names before it merges | The mapper and the selection are the only places that know them |
| The backend branch rewrites its history when it updates | Move only the frontend commits with `git rebase --onto`, as for the rest of the stack |
| The field popover keeps the old layout until the next pull request | Accepted: both reach `develop` together through the feature branch |
| A future origin, or `OBJECT` on a node, breaks the popover | `OBJECT` on a node makes the mapper throw a clear error, which the popover shows, and its test covers it. An origin that the frontend does not know shows as "-" |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
| --- | --- | --- |
| No changelog entry in this pull request | One entry covers the whole feature when all its pull requests are in the feature branch | An entry for each pull request would describe parts that users cannot use alone |
| No user documentation in this pull request | The documentation of the feature covers owners as a whole | It would describe a popover whose field part changes in the next pull request |

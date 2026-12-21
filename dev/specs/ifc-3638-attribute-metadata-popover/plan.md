# Implementation Plan: Owners and sources in the attribute metadata popover

**Branch**: `bab-attribute-metadata-popover-ifc-3638` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3638-attribute-metadata-popover/spec.md`

## Summary

Users view the last update, the owners and the sources of an attribute in the info button beside it on the details
page. The details request already selects the metadata of each attribute; it also selects the account of the last
update, the owners and the sources. A mapper turns them into the domain types of the node popover, and the attribute
popover renders the rows of the node popover. Relationship popovers keep today's rows, with the width of the
attribute popover.

The change is in the frontend only. It is stacked on the node metadata popover and reuses its rows, its types and
its mapper.

## Technical Context

**Language/Version**: TypeScript 6

**Primary Dependencies**: React 19 with the React Compiler, TanStack Query, `@infrahub/ui` (React Aria), Tailwind
CSS 4, `json-to-graphql-query`. No new dependency.

**Storage**: N/A. The feature only reads data.

**Testing**: Vitest in browser mode for the mappers, the request and the attribute row. pytest-playwright for
`tests/e2e/`.

**Target Platform**: The browsers that the Infrahub frontend supports

**Project Type**: Web application, frontend part

**Performance Goals**: No added request. Every request that selects the metadata of attributes selects 3 more fields
for each attribute ([research.md](research.md), R3).

**Constraints**: The field popovers have the width of the node popover, 20 rem.

**Scale/Scope**: The info button of every attribute on the details pages that show attribute rows

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result | Reason |
| --- | --- | --- |
| I. Schema-driven integrity | Pass | The mapper takes the generated types of the attribute's metadata. No generated file changes by hand |
| II. Branch-safe by default | Pass | The details request keeps sending the branch and the date, and both are in its key |
| III. Type safety | Pass | `NodeAttributeWithMetadata` requires the new fields. No `any`, `as` or `!` in new code |
| IV. Test discipline | Pass | Mapper and request tests, the component test of the attribute row, browser tests updated and passed in CI |
| V. Query performance | Pass, with a risk | No added request. The added fields reach the object form, the profiles and the template picker too (R3) |
| VI. Security | Pass | Read only. The API decides what a user can read |
| VII. Simplicity | Pass | Reuses the rows and the mapper of the node popover. One frame for every field popover |
| Quality gate 5, changelog | Exception | See Complexity Tracking |
| Documentation requirements | Exception | See Complexity Tracking |

**After the design**: Same result.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3638-attribute-metadata-popover/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── attribute-metadata.graphql
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

```text
frontend/app/src/
├── shared/api/graphql/
│   ├── fragments.ts                          # changed: exports lineageMetadataFragment
│   └── utils.ts                              # changed: withMetadata adds updated_by, ownership, sources
└── entities/nodes/object/
    ├── api/
    │   ├── get-object-from-api.ts            # changed: types the response with NodeObjectWithMetadataResponse
    │   ├── node-metadata.mappers.ts          # changed: OBJECT origin, exports toLineageMetadata
    │   └── node.mappers.ts                   # new: mapToNodeObjectWithMetadata
    ├── domain/
    │   ├── model/node-metadata.ts            # changed: { from: "object" }, LineageMetadata
    │   ├── model/node.ts                     # changed: updated_by and LineageMetadata on NodeAttributeWithMetadata
    │   ├── use-cases/get-object.ts           # changed: maps the node
    │   └── use-cases/get-object-for-editing.ts # changed: maps the node
    └── ui/
        ├── metadata/
        │   ├── field-metadata-popover.tsx    # changed: the frame, content as children
        │   ├── relationship-metadata-list.tsx # new: today's rows, for relationships
        │   ├── attribute-metadata-list.tsx   # new: Updated, owners and sources
        │   ├── field-metadata.tsx            # changed: content as children, label always shown
        │   └── owners-row.tsx                # changed: the object origin
        └── object-details/                   # changed: rows pass their content

tests/e2e/                                    # changed: the tests listed in research.md, R11
```

Each new or changed mapper has its `.test.ts` file next to it. The component test of the attribute row covers the
attribute popover, the test of `FieldMetadataPopover` covers the frame, and the new
`relationship-metadata-list.test.tsx` covers the relationship rows.

**Structure Decision**: Everything stays in `entities/nodes/object`, which owns the details page, the node popover
and its rows.

## Design

### Loading

- `addAttributesToRequest` selects `updated_by`, `ownership` and `sources` when `withMetadata` is set, and keeps the
  deprecated fields ([research.md](research.md), R1). The selection of the owners and the sources comes from
  `lineageMetadataFragment` (R2), as in [contracts/attribute-metadata.graphql](contracts/attribute-metadata.graphql).
- `getObjectFromApi` types its response. `getObject` calls it as today, then `mapToNodeObjectWithMetadata` with the
  node (R4). It returns `NodeObjectWithMetadata`, by the rules in [data-model.md](data-model.md).
  `getObjectForEditing` calls the same mapper, because its result has the same type.
- `useGetObject` and its query key do not change.

### Mapper changes for the node and the attribute

- `toOrigin` maps `OBJECT` to `{ from: "object" }` (R5).
- `toMetadataNodes` keeps the order of the response, as it already does for the node (R6).
- `toLineageMetadata`, from the node popover pull request, maps `ownership` and `sources` and keeps a null `ownership`
  as null. It is exported so that `mapToNodeObjectWithMetadata` uses it too.

### Components

- `FieldMetadataPopover` renders the info button, its hover reveal, the popover with `data-testid="metadata-tooltip"`,
  and the header with the label and an optional action. Its content comes as `children` (R8).
- `RelationshipMetadataList`, in its own file, holds today's rows: "Source", "Updated at", "Update time",
  "Owner" and "Is protected". `ObjectRelationshipRow` and `ObjectProfilesGroupsCard` pass it.
- `AttributeMetadataList` takes a `NodeAttributeWithMetadata` and renders, in a `MetadataList`:
  `MetadataDateRow` "Updated" with `updated_by`, then `LineageMetadataRows`.
- `LineageMetadataRows`, from the node popover pull request, renders `OwnersRow` and `SourcesRow` when `ownership` is not
  null.
- `FieldMetadata` takes the content as `children`. It always passes the label of the field, and the Edit button
  only when the field is not read-only. It keeps the lock icon and the edit panel.
- `OwnersRow` reads "Inherited from the object" for `{ from: "object" }`. `SELF` reads "Set directly", from the node
  popover pull request (R7).

### Accessibility

- The rows stay a description list, and a row that opens a card stays a `Disclosure`, as in the node popover.
- The info button keeps its name "View metadata", which the tests use.

## Order of work

1. Change the shared mapper: the `OBJECT` origin and the exports. Update its test.
2. Export `lineageMetadataFragment` and add the new fields to `withMetadata`, with the test of the request.
3. Add `LineageMetadata` and the new attribute fields, `mapToNodeObjectWithMetadata` and its test, and change `getObject`
   and `getObjectForEditing` (R12).
4. Add the object origin to `OwnersRow`.
5. Turn `FieldMetadataPopover` into the frame, move today's rows into `RelationshipMetadataList` in its own file,
   and change `FieldMetadata` and the relationship callers.
6. Add `AttributeMetadataList`, use it in `ObjectAttributeRow`, and rewrite the attribute row's component test.
7. Update the browser tests.
8. Check whether saving the unchanged edit panel keeps the owners, and report the result (R10). Done in the code:
   it keeps them.

## Risks

| Risk | What reduces it |
| --- | --- |
| The template picker and the object form get slower with the added fields | Not measured. The fields are small, and a separate request stays possible if a page is measured as slow |
| Saving the unchanged edit panel removes owners | Checked in the code in step 8: it keeps them (R10) |
| A browser test looks for a pool or a profile link that a closed card now hides | The tests of R11 are run and changed in step 7 |
| The owners API changes its names before it merges | The mappers and the shared fragment are the only places that know them |
| The backend branch rewrites its history when it updates | Move only the frontend commits with `git rebase --onto`, as for the rest of the stack |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
| --- | --- | --- |
| No changelog entry in this pull request | One entry covers the whole feature when all its pull requests are in the feature branch | An entry for each pull request would describe parts that users cannot use alone |
| No user documentation in this pull request | The documentation of the feature covers owners as a whole. The lineage tutorial and its screenshot still show the old popover until then | It would describe a popover whose relationship part changes in a later pull request |

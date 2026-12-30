---

description: "Task list for owners and sources in the relationship metadata popover"
---

# Tasks: Owners and sources in the relationship metadata popover

**Input**: Design documents from `dev/specs/ifc-3638-relationship-metadata-popover/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/relationship-metadata.graphql](contracts/relationship-metadata.graphql)

**Tests**: Included. The constitution requires tests with each feature, and [research.md](research.md), R8, lists
them.

**Organization**: The spec has one user story. All frontend paths are under `frontend/app/`, and `<object>` stands
for `frontend/app/src/entities/nodes/object`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (US1)

## Rules that apply to every task

- Import React as `import React from "react"` and call `React.useState`, never named imports from `"react"`.
- Import remeda as `import * as R from "remeda"`.
- No `useMemo` or `useCallback`: the React Compiler is on.
- Declare components with `function Foo()`. Prop types are interfaces.
- No new `any`, `as` or `!`.
- Comments only for a non-obvious reason, one line. No comment names a ticket, a spec or a task.
- Component tests use bare `// GIVEN`, `// WHEN`, `// THEN` markers, at most one of each per test. A test name
  states the rule it protects.
- Text that users view says "object", never "node".

---

## Phase 1: Setup

**Purpose**: A worktree that builds and a backend to check against

- [X] T001 Install the frontend dependencies of the worktree with `cd frontend/app && pnpm run setup`, then check that
  `frontend/app/src/shared/api/graphql/generated/types.ts` has `ownership` and `sources` on a `NestedEdged` type and
  on a `NestedPaginated` type
- [ ] T002 [P] Start a local Infrahub that runs the backend of this branch with the demo data, following the
  prerequisites of [quickstart.md](quickstart.md)

---

## Phase 2: Foundational

**Purpose**: The relationship types and the details data with the owners and the sources of each relationship. The
popover builds on it.

**⚠️ CRITICAL**: The user story cannot begin until this phase is complete

### Domain and response types

- [X] T003 In `<object>/domain/model/node.ts` (research R3, [data-model.md](data-model.md)):
  - rename today's `NodeRelationshipOneWithMetadata` (`node` and `properties: NodeRelationshipMetadata`) to
    `NodeRelationshipEdgeWithMetadata`
  - add `NodeRelationshipOneWithMetadata extends NodeRelationshipEdgeWithMetadata, LineageMetadata`
  - make `NodeRelationshipManyWithMetadata` extend `NodeRelationshipMany` and `LineageMetadata`, with
    `edges: Array<NodeRelationshipEdgeWithMetadata>`
  - keep `NodeRelationshipMetadata` unchanged. `ownership` stays nullable, as in `LineageMetadata`
- [X] T004 In `<object>/api/get-object-from-api.ts`, add `NodeRelationshipOneWithMetadataResponse` (the edge fields
  and `LineageMetadataResponse`) and `NodeRelationshipManyWithMetadataResponse` (`edges` of
  `NodeRelationshipEdgeWithMetadata` and `LineageMetadataResponse`), and use them in the record of
  `NodeObjectWithMetadataResponse` in place of `NodeRelationshipWithMetadata` (depends on T003)

### Mapper

- [X] T005 In `<object>/api/node.mappers.ts`, map every field that has `ownership`, attribute or relationship, the
  same way (research R4): keep every other field unchanged and replace `ownership` and `sources` with
  `toLineageMetadata`. Replace `isNodeAttributeWithMetadataResponse` with `hasLineageMetadata`, a type guard to
  `Extract<NodeFieldResponse, LineageMetadataResponse>` (depends on T004)
- [X] T006 In `<object>/api/node.mappers.test.ts`, change the test that keeps a relationship unchanged, and add tests
  in the API shape (depends on T005):
  - a relationship with one peer, with 2 owners from a profile and 1 source: `node` and `properties` unchanged, the
    owners and the source mapped
  - a relationship with one peer and no peer: `node` null, the owners mapped
  - a relationship with 2 peers and owners taken from the node: `edges` unchanged, `{ from: "object" }`
  - a relationship with no peers and a null `ownership`: `ownership` stays null

### Details data

- [X] T007 [P] In `addRelationshipsToRequest` of `frontend/app/src/shared/api/graphql/utils.ts`, when `withMetadata`
  is set, add `...lineageMetadataFragment` next to `node` for a relationship with cardinality `one`, and next to `edges`
  for a relationship with cardinality `many`, never inside `edges`. Keep `properties` on every peer (research R2)
- [X] T008 In `frontend/app/src/shared/api/graphql/utils.test.ts`, change the test "should add metadata when
  withMetadata is true" to expect the selection of
  [contracts/relationship-metadata.graphql](contracts/relationship-metadata.graphql) for both cardinalities, and check
  that a request without `withMetadata` has no `ownership` or `sources` (depends on T007)

### Callers of the types

- [X] T009 Make the code and the tests compile with the new types (depends on T003):
  - in `frontend/app/tests/fake/node.ts`, add `generateLineageMetadata`, which returns `ownership: null` and
    `sources: { nodes: [], deletedCount: 0 }`, and give `generateRelationshipNodeWithMetadata` these defaults, so that
    it matches the `NodeRelationshipOneWithMetadata` it returns
  - every literal typed as `NodeRelationshipOneWithMetadata` or `NodeRelationshipManyWithMetadata` in the tests gets
    `...generateLineageMetadata()`
  - `resolve-relationship-data.ts`, `getRelationshipDefaultValue.ts` and `object-profiles-groups-card.tsx` compile
    unchanged, because the edges of `NodeRelationshipManyWithMetadata` now have the edge type

**Checkpoint**: `pnpm exec betterer ci` passes, and the existing relationship row tests still pass.

---

## Phase 3: User Story 1 - Find who owns a relationship and where its owners come from (Priority: P1) 🎯 MVP

**Goal**: Each relationship row of the details card has one info button, whose popover shows the label, the owner
row and the source row.

**Independent Test**: Open the details page of a device whose "Site" relationship takes the "Network team" owners
from the profile "Edge devices", open the info button of the "Site" row, and compare the rows with what is set
([quickstart.md](quickstart.md)).

### Popover content

- [X] T010 [US1] Rename `<object>/ui/metadata/relationship-metadata-list.tsx` to
  `<object>/ui/metadata/relationship-properties-list.tsx`, its component to `RelationshipPropertiesList` and its prop
  `metadata` to `properties`, and give its `PropertyList` `className="w-full"` so that the table fills the popover.
  Rename its test to `relationship-properties-list.test.tsx` and change only the names in it. In
  `<object>/ui/object-details/object-profiles-groups-card.tsx`, use
  `<RelationshipPropertiesList properties={edge.properties} />` (research R5)
- [X] T011 [US1] Create `<object>/ui/metadata/relationship-metadata-list.tsx` with
  `RelationshipMetadataList({ lineageMetadata }: { lineageMetadata: LineageMetadata })`: a `MetadataList` that holds
  `LineageMetadataRows lineageMetadata={relationship}`, as `AttributeMetadataList` does without its "Updated" row
  (depends on T010)

### Relationship rows

- [X] T012 [US1] In `<object>/ui/object-details/object-data-display/object-relationship-row.tsx` (research R6, R7;
  depends on T003, T011):
  - `RelationshipOneRow`: keep `FieldMetadata` with `metadata={relationshipProperties}`, and pass
    `<RelationshipMetadataList lineageMetadata={relationshipData} />` as its `children`
  - `RelationshipManyRow`: remove the lock icon, the `FieldMetadataPopover` and the `HOVER_REVEAL_AREA` class of
    each peer. List the peers with `RelatedNodeLinks({ nodes }: { nodes: NodeCore[] })`, which takes the peers that
    are not null. Give the row `className={HOVER_REVEAL_AREA}`, and render after the list of peers one
    `FieldMetadataPopover` with `revealOnHover`, `title` set to the label of the relationship from `useFieldLabel`, no
    `action`, and `<RelationshipMetadataList lineageMetadata={relationshipData} />` as `children`
  - a row with several peers and no peer shows "-" and the same info button
- [X] T013 [US1] Leave `<object>/ui/object-details/object-data-display/object-data-display.tsx` unchanged: a row that
  a pool fills shows the owners of its `_from_resource_pool` relationship (research R7; depends on T012)

### Tests

- [X] T014 [US1] In `<object>/ui/object-details/object-data-display/object-relationship-row.test.tsx`, give the
  fixtures `ownership` and `sources`, keep the tests of the label, the link, "-", the Edit button, the
  lock icon and the open popover, and add one test for each acceptance scenario of [spec.md](spec.md), opening the
  popover with the button "View metadata" (depends on T012):
  - the label "Site", then the owner row with "Network team", then the source row; no "Updated", "Update time",
    "Updated at" or "Is protected" row
  - the owner card: "Inherited from" with the profile badge, and the owner with a link
  - a relationship with 3 peers: one button "View metadata" in the row, and no lock icon
  - a relationship with several peers and no peer: the button, and "Inherited from the object" in the owner card
  - "-" for the owner and the source when nothing is set
  - a relationship with one peer that the user can edit: the Edit button beside the label
  Replace the test "shows only the metadata icon of the hovered related node" with one that shows the button of the
  row only while the pointer is over the row
- [X] T015 [P] [US1] In `<object>/ui/object-details/object-data-display/object-data-display.test.tsx`, give the
  relationship fixtures `ownership` and `sources`, and keep the test "edits the metadata of a relationship without
  changing its peer" passing. No pool row test: the row has no logic of its own for pools (depends on T013)

**Checkpoint**: User story 1 works: every relationship row of the details card has one info button that shows the
owners and the sources of the relationship. The Profiles and Groups card keeps its rows.

---

## Phase 4: Polish & Cross-Cutting Concerns

- [X] T016 Run the frontend CI gate from `frontend/app/AGENTS.md`: `cd frontend && pnpm exec biome ci .`,
  `cd frontend/app && pnpm knip`, `pnpm exec betterer ci` and `pnpm test`, and fix what they report
- [ ] T017 Run the browser tests that open a metadata popover, listed in [research.md](research.md), R8, with
  `--pdb` as `AGENTS.md` describes, and confirm that none of them changes
- [ ] T018 Run the checks of [quickstart.md](quickstart.md) on the stack of T002, and report the result to the user

---

## Dependencies & Execution Order

- **Setup (T001–T002)**: no dependencies.
- **Foundational (T003–T009)**: after T001. T003 first; T004 after T003; T005–T006 after T004; T007–T008 in parallel
  with T004–T006; T009 after T003.
- **User story 1 (T010–T015)**: after the foundational phase. T010 first; T011 after T010; T012 after T011; T013 and
  T014 after T012; T015 after T013.
- **Polish (T016–T018)**: after user story 1. T018 needs T002.

### Parallel Opportunities

- T002 runs while the code changes.
- T007 and T008 (request) run in parallel with T004 to T006 (types and mapper): they touch different files.
- T015 runs in parallel with T014: different test files.

## Parallel Example: User Story 1

```text
After T013:
  T014 object-relationship-row.test.tsx
  T015 object-data-display.test.tsx
```

## Implementation Strategy

### MVP first

The spec has one user story, so the MVP is the whole feature: phases 1 to 3. Stop at the checkpoint of phase 3,
check the popover on the stack of T002, then run phase 4.

### Commits

One commit for each group of the order of work in [plan.md](plan.md): types and mapper, request, callers of the
types, rename, popover and rows. The commits stay on `bab-relationship-metadata-popover-ifc-3638`,
stacked on the attribute metadata popover (#12106).

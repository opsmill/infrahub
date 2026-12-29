---

description: "Task list for the owners and sources of a relationship on its tab"
---

# Tasks: Owners and sources of a relationship on its tab

**Input**: Design documents from `dev/specs/ifc-3638-relationship-tab-metadata/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/relationship-lineage.graphql](contracts/relationship-lineage.graphql)

**Tests**: Included. The constitution requires tests with each feature, and [research.md](research.md), R9, lists
them.

**Organization**: The spec has one user story. All frontend paths are under `frontend/app/`, and `<object>` stands
for `frontend/app/src/entities/nodes/object`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (US1)

## Rules that apply to every task

- Import React as `import React from "react"` and call `React.useRef`, never named imports from `"react"`.
- Import remeda as `import * as R from "remeda"`.
- No `useMemo` or `useCallback`: the React Compiler is on.
- Declare components with `function Foo()`. Prop types are interfaces. A function with several parameters takes one
  object.
- No new `any`, `as` or `!`.
- Comments only for a non-obvious reason, one line. No comment names a ticket, a spec or a task.
- Component tests use bare `// GIVEN`, `// WHEN`, `// THEN` markers, at most one of each per test. A test name
  states the rule it protects. Find elements by role and accessible name.
- Text that users view says "object", never "node".
- `shared/` and `LinkTab` do not change (research R5).

---

## Phase 1: Setup

**Purpose**: A worktree that builds and a backend to check against

- [X] T001 Install the frontend dependencies of the worktree with `cd frontend/app && pnpm run setup`, then check that
  `frontend/app/src/shared/api/graphql/generated/types.ts` has `count`, `ownership` and `sources` on a
  `NestedPaginated` type
- [ ] T002 [P] Start a local Infrahub that runs the backend of this branch with the demo data, following the
  prerequisites of [quickstart.md](quickstart.md)

---

## Phase 2: Foundational

**Purpose**: The query that returns the owners and the sources of one relationship. Both tabs build on it.

**⚠️ CRITICAL**: The user story cannot begin until this phase is complete

### Types

- [X] T003 No new type: the query returns a `LineageMetadata` and its response field is a `LineageMetadataResponse`
  ([data-model.md](data-model.md)). Changed on 2026-12-18: the first version added `RelationshipLineage` with a
  `count`

### Request

- [X] T004 Create `<object>/api/get-relationship-lineage-metadata-from-api.ts`, after `get-node-metadata-from-api.ts`
  (research R1):
  - a private query builder that takes `objectKind` and `relationshipName`, names the query
    `GetRelationshipLineageMetadata${objectKind}_${relationshipName}`, asks for the node by `ids`, and selects
    `edges { node { [relationshipName]: lineageMetadataFragment } }` with `lineageMetadataFragment` from
    `@/shared/api/graphql/fragments`, as in
    [contracts/relationship-lineage.graphql](contracts/relationship-lineage.graphql)
  - `export interface GetRelationshipLineageMetadataFromApiParams extends ContextParams` with `objectKind`, `objectId` and
    `relationshipName`
  - `export const getRelationshipLineageMetadataFromApi` that calls `graphqlClient.query` with `variables: { ids: [objectId] }`
    and `context: { branch: branchName, date: atDate }`, typed with a response record of
    `{ edges: Array<{ node: Record<string, LineageMetadataResponse> }> } | undefined`
- [X] T005 [P] Create `<object>/api/get-relationship-lineage-metadata-from-api.test.ts`, after
  `get-node-metadata-from-api.test.ts` (mock `@/shared/api/graphql/client`), with tests that check:
  - the request asks for the node by its ID, on the given branch and date
  - the request selects `ownership` with `origin`, `origin_node` and `owners`, and `sources` on the relationship it
    is given, and no `edges` under the relationship

### Use case

- [X] T006 Create `<object>/domain/use-cases/get-relationship-lineage-metadata.ts`, after `get-node-metadata.ts` (research R3):
  - `export type GetRelationshipLineageMetadataParams = GetRelationshipLineageMetadataFromApiParams`
  - `getRelationshipLineageMetadata` throws the first GraphQL error message, throws
    `Cannot find ${objectKind} with id ${objectId}` when the node is missing, as
    `entities/nodes/relationships/domain/use-cases/get-relationship-count.ts::getRelationshipCount` does, and
    returns `toLineageMetadata(field)` with `toLineageMetadata` from `<object>/api/node-metadata.mappers.ts`
- [X] T007 [P] Create `<object>/domain/use-cases/get-relationship-lineage-metadata.test.ts` (mock
  `getRelationshipLineageMetadataFromApi`, with the API response written in the test), with tests that check:
  - owners from a profile become `{ status: "owners", origin: { from: "profile", node } }`, and a deleted source is
    counted in `sources.deletedCount`
  - a missing node throws `Cannot find <kind> with id <id>`

### Query

- [X] T008 In `<object>/ui/queries/object.query-keys.ts`, add `relationshipLineageMetadata` with params
  `RelationshipLineageMetadataKeysParams` (`ObjectKeysBaseParams` with `objectId` and `relationshipName`), returning
  `[...objectQueryKeys.lists(params), params.objectId, params.relationshipName, "lineage"] as const` (research R4)
- [X] T009 [P] In `<object>/ui/queries/object.query-keys.test.ts`, add a test that the key starts with the branch, the
  date and the kind, and ends with the object ID, the relationship name and `"lineage"`
- [X] T010 Create `<object>/ui/queries/get-relationship-lineage-metadata.query.ts`, after `get-node-metadata.query.ts`:
  - `getRelationshipLineageMetadataQueryOptions(params: GetRelationshipLineageMetadataParams)` with the key of T008 and
    `getRelationshipLineageMetadata` as `queryFn`
  - `useGetRelationshipLineageMetadata(params, config: QueryConfig<typeof getRelationshipLineageMetadataQueryOptions> = {})` that
    reads the branch with `useCurrentBranch` and the date with `datetimeAtom`, so the tab can pass `enabled`

**Checkpoint**: `pnpm test src/entities/nodes/object/api src/entities/nodes/object/domain src/entities/nodes/object/ui/queries` passes

---

## Phase 3: User Story 1 - Find who owns a relationship from its tab (Priority: P1) 🎯 MVP

**Goal**: Every relationship tab of the details page and of the IPAM details page turns its count into an info
button on hover, and the button opens the owners and the sources of the relationship under the tab.

**Independent Test**: The "Independent Test" of [spec.md](spec.md), User Story 1, and steps 2 to 8 of
[quickstart.md](quickstart.md).

### Popover header

- [X] T011 [US1] In `<object>/ui/metadata/field-metadata-popover.tsx`, export `FieldMetadataHeader` and its props
  interface, unchanged (research R6)

### Tab component

- [X] T012 [US1] Create `<object>/ui/metadata/relationship-metadata-tab.tsx` with `RelationshipMetadataTab`
  (research R5, R6, R7, R8; prototype
  `frontend/app/src/pages/proto/relationship-tab-metadata/metadata.tsx::TabCountSwap` and `tabs.tsx` on the branch
  `bab-proto-lineage-filters`). Props interface: `objectKind`, `objectId`, `relationshipName`, `to`,
  `scrollIntoViewOnActive?`, `label`, `badge: React.ReactNode`, `children` (the link content). It calls
  `useGetRelationshipLineageMetadata` with `enabled` set by the first `pointerenter` or `focus` on the box, and renders:
  - a box `div` with `group/tab relative`, held in `React.useRef`, and the class
    `[&:is(:hover,:has([aria-expanded=true]))>a:not([aria-current])]:border-border-strong` with the matching
    `text-foreground`, so an inactive tab keeps its hover look while the pointer is on the button or the popover is
    open
  - the unchanged `LinkTab` from `@/shared/components/ui/link` with `to` and `scrollIntoViewOnActive`, holding
    `children` and the badge in a `span` that fades out and scales to 0.75 when the box is hovered, has focus inside
    or has an open popover (`group-[:is(:hover,:focus-within,:has([aria-expanded=true]))]/tab:`), entering in 250 ms
    with `ease-out` and leaving in 150 ms with `ease-in`, with `motion-reduce:transition-none`
  - a `span` with `absolute inset-y-0 right-3 grid place-items-center
    [@media(hover:none)]:hidden`, holding an `aria-hidden` invisible copy of the badge and the info button in the
    same cell (`col-start-1 row-start-1`), so the button is centered on the count
  - the button: `Button` from `@infrahub/ui`, `variant="ghost"`, `size="xxs"`, `aria-label={`View ${label} metadata`}`,
    the `mdi:information-slab-circle-outline` icon, fading in from a scale of 0.5 with the same timings
  - in a `PopoverTrigger` with the button: `Popover` with `triggerRef` of the box, `placement="bottom start"` and
    `className="w-80 overflow-y-auto"`, holding `<FieldMetadataHeader title={label} />` and
    a small component that shows `LoadingIndicator` while the request is pending, `ErrorScreen` when it fails, and
    `<RelationshipMetadataList lineageMetadata={data} />` when it is done
- [X] T013 [US1] In `<object>/ui/object-tabs.tsx`, change `RelationshipTab` to render `RelationshipMetadataTab` with
  today's `to` and `scrollIntoViewOnActive`, its object kind, object ID and relationship name, the relationship label
  as `label` and `children`, and as `badge` today's `Spinner` while the count is pending, or else today's grey
  `Badge` with the count. It keeps `useGetRelationshipCount`
- [X] T014 [US1] In `<object>/ui/object-details/object-details-tab.tsx`, change `ObjectDetailsTab` the same way: the
  icon of the peer kind and the label as `children`, `to ?? constructPathForIpam(relationship.name)` as `to`, and as
  `badge` today's blue `Badge` with the count, empty while pending

### Tests

- [X] T015 [US1] In `<object>/ui/object-details/object-details-tabs.test.tsx`, add
  `vi.mock("<object>/domain/use-cases/get-relationship-lineage")` resolving a `LineageMetadata` built with
  `generateLineageMetadata`, keep the mock of the count query, and add tests that check:
  - the link of a relationship tab is named with its label and its count, such as "Interfaces 0"
  - no request for the owners before the tab is hovered, and one request after
  - the info button "View Interfaces metadata" opens a popover with "Interfaces", the owner row and the source row,
    and no Edit button
  - the tab keeps its width when the info button shows (compare the width of the tab box before and after hovering it)
  - the "Objects" tab of a repository has no info button
- [X] T016 [P] [US1] Create `<object>/ui/object-details/object-details-tab.test.tsx` for the IPAM tab, with the same
  use case mock and a mock of the count query, and tests that check:
  - the link is named with its label and its count
  - the info button opens the owner row and the source row

### End-to-end

- [ ] T017 [US1] In `tests/e2e/objects/test_object_relationships.py`, add a test as admin that opens the platform
  "Cisco IOS", hovers the "Devices 10" link, opens the button "View Devices metadata", and checks that the popover
  shows "Devices" and an owner row and a source row. Run it with
  `uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_relationships.py -s --pdb`

**Checkpoint**: User Story 1 works on its own: `pnpm test src/entities/nodes/object` passes, and the end-to-end tests
that open "Devices 10" and "Interfaces15" pass unchanged

---

## Phase 4: Polish & Cross-Cutting Concerns

**Purpose**: The CI gate and the checks on a running stack

- [X] T018 Run `cd frontend && pnpm biome:fix`, then `pnpm exec biome ci .`, and from `frontend/app` run
  `pnpm knip` and `pnpm exec betterer ci`
- [ ] T019 Run `uv run pytest -c tests/e2e/pytest.ini tests/e2e/objects/test_object_details.py -s --pdb` to check
  that the test opening "Interfaces15" still passes
- [ ] T020 Follow every step of "Check on a running stack" in [quickstart.md](quickstart.md), and report each result
- [X] T021 Grep the diff for every name that [plan.md](plan.md) and [research.md](research.md) state
  (`getRelationshipLineageMetadataFromApi`, `getRelationshipLineageMetadata`, `useGetRelationshipLineageMetadata`,
  `objectQueryKeys.relationshipLineageMetadata`, `RelationshipMetadataTab`, `FieldMetadataHeader`), and update every file of
  `dev/specs/ifc-3638-relationship-tab-metadata/` that states a name or a decision the code no longer matches

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies. T002 is only needed for T017, T019 and T020.
- **Foundational (Phase 2)**: Depends on T001. Blocks the user story.
- **User Story 1 (Phase 3)**: Depends on Phase 2.
- **Polish (Phase 4)**: Depends on Phase 3.

### Within Phase 2

- T003 → T004 → T006 → T010. T008 before T010.
- T005 after T004, T007 after T006, T009 after T008.

### Within User Story 1

- T011 → T012 → T013 and T014 → T015 and T016 → T017.

### Parallel Opportunities

- T002 with any task of Phase 2.
- T005, T007 and T009 with each other, once their source task is done.
- T013 and T014 touch different files once T012 is done. T016 with T015.

---

## Parallel Example: Phase 2 tests

```text
Task: "T005 Request test in <object>/api/get-relationship-lineage-metadata-from-api.test.ts"
Task: "T007 Use case test in <object>/domain/use-cases/get-relationship-lineage-metadata.test.ts"
Task: "T009 Key test in <object>/ui/queries/object.query-keys.test.ts"
```

---

## Implementation Strategy

### MVP

User Story 1 is the whole feature: Phase 1, Phase 2 and Phase 3, then the checks of Phase 4.

### Commits

One commit for each step of the "Order of work" in [plan.md](plan.md), each with its tests, so that review can follow
the query first and the tabs after.

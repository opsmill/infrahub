---

description: "Task list for owners and sources in the attribute metadata popover"
---

# Tasks: Owners and sources in the attribute metadata popover

**Input**: Design documents from `dev/specs/ifc-3638-attribute-metadata-popover/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/attribute-metadata.graphql](contracts/attribute-metadata.graphql)

**Tests**: Included. The constitution requires tests with each feature, and [research.md](research.md), R11, lists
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
  `frontend/app/src/shared/api/graphql/generated/types.ts` has `OwnerOrigin.OBJECT`, and `ownership`, `sources` and
  `updated_by` on `TextAttribute`
- [ ] T002 [P] Start a local Infrahub that runs the backend of this branch with the demo data, following the
  prerequisites of [quickstart.md](quickstart.md)

---

## Phase 2: Foundational

**Purpose**: The domain types, the shared mapper, and the details data with owners and sources. The popover builds
on it.

**⚠️ CRITICAL**: The user story cannot begin until this phase is complete

### Domain types and the owner row

- [X] T003 In `<object>/domain/model/node-metadata.ts`, add `{ from: "object" }` to `OwnershipOrigin`. `LineageMetadata`
  comes from the node popover pull request ([#12096](https://github.com/opsmill/infrahub/pull/12096)). In
  `<object>/domain/model/node.ts`, add
  `updated_by: NodeCore | null` to `NodeAttributeMetadata`, make `NodeAttributeWithMetadata` extend `LineageMetadata`,
  and export `NodeCorePropertyValue` for the wire types. Add the three fields to every literal typed as
  `NodeAttributeWithMetadata`: the IPAM create forms and the fixtures, with `updated_by: null`,
  `ownership: null` and `sources: { nodes: [], deletedCount: 0 }`, and the same defaults in
  `generateNodeAttributeWithMetadata` in `frontend/app/tests/fake/node.ts`
- [X] T004 In `Origin` of `<object>/ui/metadata/owners-row.tsx`: `object` reads "Inherited from the object" with no
  link; the other origins do not change. "Set directly" for `self` comes from the node popover pull request
  (depends on T003)

### Shared mapper

- [X] T005 In `<object>/api/node-metadata.mappers.ts` (depends on T003):
  - `toOrigin`: `OwnerOrigin.OBJECT` returns `{ from: "object" }`, and the thrown error is removed
  - export `toLineageMetadata`, which the node popover pull request adds for `mapToNodeMetadata`
- [X] T006 [P] In `<object>/api/node-metadata.mappers.test.ts`: replace the test of the `OBJECT` error with one that
  maps `OBJECT` to `{ from: "object" }`, and keep the other tests (depends on T005)
- [X] T007 [P] Check that the node popover keeps owners and sources in the order of the response, in
  `<object>/api/node-metadata.mappers.ts` and in `dev/specs/ifc-3638-node-metadata-popover/`. The base branch
  already does, so nothing changes

### Details data

- [X] T008 [P] In `frontend/app/src/shared/api/graphql/fragments.ts`, export `lineageMetadataFragment`, which the node
  popover pull request adds for `nodeMetadataFragment`
- [X] T009 In `addAttributesToRequest` of `frontend/app/src/shared/api/graphql/utils.ts`, add to the `withMetadata`
  fragment `updated_by: nodeCoreFragment` and `...lineageMetadataFragment`. Keep
  `updated_at`, `is_default`, `is_from_profile`, `is_protected`, `source` and `owner`. Do not change
  `addRelationshipsToRequest` (depends on T008)
- [X] T010 In `frontend/app/src/shared/api/graphql/utils.test.ts`, change the tests of `addAttributesToRequest` with
  `withMetadata` to expect the selection of [contracts/attribute-metadata.graphql](contracts/attribute-metadata.graphql)
  (depends on T009)
- [X] T011 [P] In `<object>/api/get-object-from-api.ts`, type the response with `NodeAttributeWithMetadataResponse`
  (which extends `LineageMetadataResponse`) and `NodeObjectWithMetadataResponse`. Create `<object>/api/node.mappers.ts` with
  `mapToNodeObjectWithMetadata(node: NodeObjectWithMetadataResponse): NodeObjectWithMetadata`: for each field that
  holds `ownership` (a type guard), replace `ownership` and `sources` with `toLineageMetadata`. Keep every other field
  of the node and of the attribute unchanged (depends on T003, T005)
- [X] T012 [P] Create `<object>/api/node.mappers.test.ts`: an attribute with 2 owners from a profile and 2
  sources, an attribute set to no owner on itself, an attribute that takes the owners of its node, an attribute with
  a null `ownership`, a relationship and the core fields left unchanged (depends on T011)
- [X] T013 In `<object>/domain/use-cases/get-object.ts`, return `mapToNodeObjectWithMetadata(node)` for the first
  node of the response. Keep the "Cannot find" error. In `<object>/domain/use-cases/get-object-for-editing.ts`, read
  the profiles from the response, then map the node with the same mapper; `objectDetails` becomes a
  `NodeObjectWithMetadata` (depends on T011)

**Checkpoint**: `pnpm exec betterer ci` stays at 108 issues. The node popover does not change.

---

## Phase 3: User Story 1 - Find who owns an attribute and where its value comes from (Priority: P1) 🎯 MVP

**Goal**: The attribute popover shows its label, "Updated", the owners and the sources. Relationship popovers keep
today's rows.

**Independent Test**: Open the details page of a device whose `description` takes 2 owners from a profile and its
value from a repository, open the info button beside it, and compare the rows with what is set
([quickstart.md](quickstart.md)).

### Frame of the field popovers

- [X] T014 [US1] In `<object>/ui/metadata/field-metadata-popover.tsx`, turn `FieldMetadataPopover` into the frame:
  props `title?`, `action?`, `revealOnHover?` and `children`; it keeps the button ("View metadata",
  `data-testid="view-metadata-button"`), the hover reveal, the `Popover` with `data-testid="metadata-tooltip"` and the
  classes of the node popover, `w-80 overflow-y-auto`, and
  `FieldMetadataHeader`, and renders `children` under the header. Move today's `items`, `PropertyList` and
  `SourceValue` into `RelationshipMetadataList({ metadata }: { metadata: NodeRelationshipMetadata })`, in a new
  `<object>/ui/metadata/relationship-metadata-list.tsx`
- [X] T015 [US1] Split `<object>/ui/metadata/field-metadata-popover.test.tsx`: the header and hover checks stay,
  with plain content as `children`; the checks of the rows move to a new
  `<object>/ui/metadata/relationship-metadata-list.test.tsx` that renders `RelationshipMetadataList` alone. Keep every
  existing check (depends on T014)
- [X] T016 [US1] In `<object>/ui/metadata/field-metadata.tsx`, take `children` (the content of the popover) and pass
  it to `FieldMetadataPopover`. Always pass `title={fieldLabel}`; pass the `EditMetadataButton` action and render
  `FieldMetadataEditSheet` only when `fieldSchema.read_only` is false. Keep the lock icon (depends on T014)
- [X] T017 [US1] In `<object>/ui/object-details/object-data-display/object-relationship-row.tsx`, pass
  `<RelationshipMetadataList metadata={relationshipProperties} />` as `children` of `FieldMetadata`, and of the
  `FieldMetadataPopover` of each peer. In `<object>/ui/object-details/object-profiles-groups-card.tsx`, pass it as
  `children` of both `FieldMetadataPopover` (depends on T014, T016)

### Attribute content

- [X] T018 [P] [US1] Create `<object>/ui/metadata/attribute-metadata-list.tsx` with
  `AttributeMetadataList({ attribute }: { attribute: NodeAttributeWithMetadata })`: a `MetadataList` with, in this
  order, `MetadataDateRow label="Updated"` with
  `updated_at` and `updated_by`, then `LineageMetadataRows lineageMetadata={attribute}`, from the node popover pull request
  (depends on T003, T004)
- [X] T019 [US1] In `<object>/ui/object-details/object-data-display/object-attribute-row.tsx`, pass
  `<AttributeMetadataList attribute={attributeData} />` as `children` of `FieldMetadata`. The types of the row and of
  its callers do not change (depends on T013, T016, T018)

### Tests

- [X] T020 [US1] In `<object>/ui/object-details/object-data-display/object-attribute-row.test.tsx`, give the fixture
  the domain fields of `NodeAttributeWithMetadata`, keep the hover test, and add one test for each acceptance scenario of
  [spec.md](spec.md), opening the popover with the button "View metadata":
  - the label, "Updated" with the time, "by" and the account, then "2 owners" and the repository
  - the owner card: "Inherited from" with the profile badge, and both owners with links
  - "No owner" with "Set directly"
  - "Inherited from the object", with no link in the card
  - "-" for the owner and the source when nothing is set
  - a number pool first among 2 sources
  - a read-only attribute: the label and no Edit button
  - no "Is protected", "Update time" or "Updated at" row (depends on T019)
- [X] T021 [P] [US1] Update the browser tests of [research.md](research.md), R11 (depends on T019):
  - `tests/e2e/objects/test_object_metadata.py::test_read_only_attribute_should_not_have_metadata_edit_button`:
    replace the cell "Source" with `get_by_text("Source", exact=True)` inside the popover
  - `tests/e2e/tutorial/tutorials/test_tutorial_2_data_lineage_and_metadata.py`: replace the check of
    "Is protectedFalse" with the check of the "Source" row, which shows whatever owners the demo data sets; replace
    the check of "Is protectedTrue" after the save by opening the edit panel again from the popover and checking that
    "is protected" is checked; keep the screenshot calls
  - `tests/e2e/objects/profiles/test_profiles.py`, `tests/e2e/resource-manager/test_number_pool.py`,
    `tests/e2e/object-template/test_template_with_profiles.py`,
    `tests/e2e/object-template/test_template_with_number_pool.py`: run each, and where the link to the pool or the
    profile sits in a closed card, select "N sources" first. Only `test_template_with_number_pool.py` changed: it read
    the pool in a table cell, and now reads the link to the pool inside the popover
  - The browser tests passed in CI on the pull request (`E2E-testing-pytest-playwright`, all 5 groups)

**Checkpoint**: User story 1 works: the attribute popover shows the owners, their origin and the sources, and
relationship popovers keep today's rows (FR-012).

---

## Phase 4: Polish & Cross-Cutting Concerns

- [X] T022 Run the frontend CI gate from `frontend/app/AGENTS.md`: `cd frontend && pnpm exec biome ci .`,
  `cd frontend/app && pnpm knip`, `pnpm exec betterer ci` and `pnpm test`, and fix what they report. Run
  `pnpm exec betterer` once to record the type names that change in the messages of existing errors
- [ ] T023 Run the browser tests changed in T021 with `--pdb`, as `AGENTS.md` describes. Not run locally; they
  passed in CI (T021)
- [ ] T024 Run the checks of [quickstart.md](quickstart.md) on the stack of T002, including "Check the edit panel",
  and report to the user whether saving the unchanged edit panel keeps the owners. Change no code for it unless the
  user decides so. Checked in the code instead of on a stack: it keeps them ([research.md](research.md), R10)

---

## Dependencies & Execution Order

- **Setup (T001–T002)**: no dependencies.
- **Foundational (T003–T013)**: after T001. T003 first; then T004, T005 and T008 in parallel; T006 and T007 after
  T005; T009–T010 after T008; T011–T013 after T005.
- **User story 1 (T014–T021)**: after the foundational phase. T014 first; T015, T016 and T018 in parallel; T017
  after T016; T019 after T013, T016 and T018; T020 and T021 after T019.
- **Polish (T022–T024)**: after user story 1. T024 needs T002.

### Parallel example

```text
After T003:  T004 (owners-row.tsx) | T005 (node-metadata.mappers.ts) | T008 (fragments.ts)
After T005:  T006 (mapper test) | T007 (node spec docs) | T011 (object-details mapper)
After T014:  T015 (popover test) | T016 (field-metadata.tsx) | T018 (attribute-metadata-list.tsx)
```

## Implementation Strategy

The feature is one story, so the MVP is the whole task list. Suggested commit points, when the user asks for commits:
after the foundational phase, after T017 (the frame, with relationship popovers keeping today's rows), and after T021. Report the
result of T024 before the pull request is opened.

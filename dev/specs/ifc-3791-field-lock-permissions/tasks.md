---

description: "Task list for the field lock from permissions"
---

# Tasks: Field lock from permissions

**Input**: Design documents from `dev/specs/ifc-3791-field-lock-permissions/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/field-permissions.graphql](contracts/field-permissions.graphql)

**Tests**: Included. The constitution requires tests with each feature, and [research.md](research.md), R8, lists
them.

**Organization**: The spec has one user story. All frontend paths are under `frontend/app/`, `<object>` stands for
`frontend/app/src/entities/nodes/object`, and `<permission>` for `frontend/app/src/entities/permission`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (US1)

## Rules that apply to every task

- Import React as `import React from "react"` and call `React.useState`, never named imports from `"react"`.
- Import remeda as `import * as R from "remeda"`.
- No `useMemo` or `useCallback`: the React Compiler is on.
- Declare components with `function Foo()`. Prop types are interfaces. A function with several parameters takes one
  object.
- Map a state to UI with a `switch` that returns JSX for each case, and branch with early returns. No render
  functions.
- Use `lucide-react` icons, sized with `className`.
- No new `any`, `as` or `!`.
- Comments only for a non-obvious reason, one line, with `//`. No comment names a ticket, a spec or a task.
- Tests use bare `// GIVEN`, `// WHEN`, `// THEN` markers, at most one of each per test. A test name states the rule
  it protects. Find elements by role and accessible name. Never assert the current behavior of a known bug.
- Text that users view says "object" and "the default branch", never "node" or "main".

---

## Phase 1: Setup

**Purpose**: Check that the branch has what the feature needs.

- [X] T001 Check that `schema/schema.graphql` has `InfrahubNodeMetadata.permissions`, `InfrahubNodePermissions.fields`
  and `InfrahubFieldPermission { field update }`, and that `cd frontend/app && pnpm codegen && pnpm codegen:graphql`
  leaves `frontend/app/src/shared/api/graphql/generated/` unchanged. Stop and report if either fails.

---

## Phase 2: Foundational

**Purpose**: The rule and the data that the lock reads. Blocks Phase 3.

- [X] T002 [P] No model change in `<permission>/domain/model/permission.ts`: the rules read `PermissionDecisionData`.
- [X] T003 [P] Write one test file per rule in `<permission>/domain/rules/` for `canEditField({ fieldSchema, fieldData, isDefaultBranch })`,
  `allowsEditInDefaultBranch` and `allowsEditInOtherBranches`, following the table in data-model, "Rule".
- [X] T004 Add the three rules in `<permission>/domain/rules/`, one file each (`allows-edit-in-default-branch.ts`,
  `allows-edit-in-other-branches.ts`, `can-edit-field.ts`), following the table of data-model,
  "Rule", and use `!canEditField(...)` for `disabled`
  in `getFormFieldFromAttribute` and `getFormFieldFromRelationship` in place of `isFieldDisabled`, which is removed.
  T003 passes.
- [X] T005 [P] Add `FieldPermissions` (`{ permissions: { edit: PermissionDecisionData } | null }`) to
  `<object>/domain/model/node.ts`, and make `NodeAttributeWithMetadata`, `NodeRelationshipOneWithMetadata` and
  `NodeRelationshipManyWithMetadata` extend it. Add `permissions: null` to the generators of
  `frontend/app/tests/fake/node.ts` that build these types, and to every other fixture that `pnpm exec betterer ci`
  reports.
- [X] T006 Add `FieldPermissionResponse` (`{ field: string; update: BranchRelativePermissionDecision }`) and
  `NodeMetadataPermissionsResponse` (`{ permissions: { fields: Array<FieldPermissionResponse> } | null }`) to
  `<object>/api/get-object-from-api.ts`, type each edge of `GetObjectResponse` as
  `{ node; node_metadata: NodeMetadataPermissionsResponse | null }`, and select
  `node_metadata: { permissions: { fields: { field: true, update: true } } }` on the edge, next to `node`, in
  `getObjectQuery`, without the `fields` argument (contracts/field-permissions.graphql).
- [X] T007 Write `<object>/api/get-object-from-api.test.ts`, following
  `<object>/api/get-object-for-editing-from-api.test.ts`: the request that `getObjectFromApi` sends selects
  `node_metadata { permissions { fields { field update } } }`.
- [X] T008 Add cases to `<object>/api/node.mappers.test.ts` for `mapToNodeObjectWithMetadata`:
  - an attribute and a relationship with an entry get its decision as `permissions.edit`
  - a field without an entry gets `null`
  - a node without `nodeMetadata` gets `null` on every field
  - a node whose `permissions` is `null` gets `null`
- [X] T009 Change `mapToNodeObjectWithMetadata` in `<object>/api/node.mappers.ts` to take `{ node, nodeMetadata }`:
  build a map from `field` to `update`, and set `permissions` on each attribute and relationship (`null` without
  an entry). Pass `{ node, nodeMetadata: edge.node_metadata }` from `<object>/domain/use-cases/get-object.ts` and
  `<object>/domain/use-cases/get-object-for-editing.ts`. T007 and T008 pass.
- [X] T029 Select `node_metadata { permissions { fields { field update } } }` on the edge in
  `<object>/api/get-object-for-editing-from-api.ts`, in place of `permissions { update_value }`, and remove the
  `withPermissions` option of `addAttributesToRequest`. Pass the data of the field to `canEditField` in
  `getFormFieldFromAttribute` and `getFormFieldFromRelationship`, and to `FieldEditLock` from the rows. Cover the request in
  `get-object-for-editing-from-api.test.ts` and the relationship decisions in `getFormFieldFromRelationship.test.ts`.

**Checkpoint**: `pnpm exec betterer ci` passes. The details page loads the decisions, and nothing shows them yet.

---

## Phase 3: User Story 1 - Find why a field cannot be edited (Priority: P1) 🎯 MVP

**Goal**: Each row of the Details card shows the lock when the user cannot edit the field on the current branch, and
the lock opens the reason and all permissions.

**Independent Test**: As the read-only user, open the details page of a device, open the lock of "Description", read
"Read only" and the sentence, then press "All permissions" and read the three rows (quickstart, step 1).

### Tests for User Story 1

- [X] T010 [P] [US1] Write `<object>/ui/metadata/field-edit-lock.test.tsx` for `FieldEditLock`:
  - no button when the field is read only in the schema, when `permissions` is `null`, and for each decision that
    allows editing on the current branch (FR-002 to FR-004)
  - for `DENY`, `ALLOW_OTHER` on the default branch and `ALLOW_DEFAULT` on another branch: a button named
    "Why can't I edit Description?" that opens the label and the sentence of data-model, "Texts" (FR-006, FR-007)
  - "All permissions" is closed when the popover opens, and pressing it shows "Read" Yes, "Edit in the default branch"
    and "Edit in other branches" with Yes or No from the decision, the same on every branch (FR-008)
  - the popover opens with the keyboard (FR-006)
- [X] T011 [P] [US1] In `<object>/ui/object-details/object-data-display/object-attribute-row.test.tsx`, replace the
  cases that check the lock with `is_protected` by cases on `permissions.edit`: `DENY` shows the lock button before the
  info button, `ALLOW` shows none, and a read-only attribute with `DENY` shows none.
- [X] T012 [P] [US1] In `<object>/ui/object-details/object-data-display/object-relationship-row.test.tsx`, replace the
  cases that check the lock with `is_protected` by cases on `permissions.edit`, and add: a relationship with several
  peers and `DENY` shows one lock, and a relationship of cardinality one without a peer and with `DENY` shows the
  lock.

### Implementation for User Story 1

- [X] T013 [US1] Add `FieldEditLock` in `<object>/ui/metadata/field-edit-lock.tsx`, with props `fieldSchema` and
  `fieldData: NodeAttributeWithMetadata | NodeRelationshipWithMetadata`, reading the label with `useFieldLabel`, as `FieldMetadata` does:
  - return `null` when `fieldSchema.read_only`, when `fieldData.permissions` is `null`, or when `canEditField` returns
    true for `useCurrentBranch().currentBranch.is_default`
  - otherwise render `PopoverTrigger` with a `Button` (`size="xs"`, `shape="circle"`, `variant="ghost"`,
    `className="text-foreground-muted"`, `aria-label` "Why can't I edit {fieldLabel}?") holding
    `<LockIcon aria-hidden="true" className="size-3.5" />`, and a `Popover` (`w-72 text-xs`), as
    `field-metadata-popover.tsx::FieldMetadataPopover` does
  - in the popover: the label and the sentence for `reason`, with a `switch` (data-model, "Texts"), then an
    "All permissions" button that opens a React Aria `Disclosure` with the three Yes/No rows (`CheckIcon` or `XIcon`
    with "Yes" or "No"), as the variant "Reason, then all permissions" of
    `pages/proto/read-only-access/details-page.tsx` on `bab-proto-lineage-filters` lays them out
  - do not wrap the button in `HoverReveal`: the lock stays visible
  T010 passes.
- [X] T014 [US1] Remove the lock from `<object>/ui/metadata/field-metadata.tsx::FieldMetadata` (the `lockIcon`
  constant, its two uses and the `LockIcon` import).
- [X] T015 [US1] Render `<FieldEditLock>` before `<FieldMetadata>` in
  `<object>/ui/object-details/object-data-display/object-attribute-row.tsx`, with `attributeSchema` and
  `attributeData`. T011 passes.
- [X] T016 [US1] In `<object>/ui/object-details/object-data-display/object-relationship-row.tsx`, render
  `<FieldEditLock>` in `RelationshipOneRow` before the `relationshipProperties &&` block, so the row shows it with or
  without a peer, and in `RelationshipManyRow` before `FieldMetadataPopover`, each with
  `relationshipSchema` and `relationshipData`. T012 passes.

**Checkpoint**: The lock works on the Details card (quickstart, steps 1 to 7).

---

## Phase 4: User Story 1 - Remove the protected flag

**Goal**: No request, row, form or type reads or writes the protected flag (FR-010 to FR-013, SC-003).

**Independent Test**: Open a details page, the metadata edit panel and a relationship tab with the network panel
open: no request contains `is_protected` (quickstart, step 8).

- [X] T017 [P] [US1] Remove `is_protected: true` from both fragments of `frontend/app/src/shared/api/graphql/utils.ts`
  (`addAttributesToRequest` and `addRelationshipsToRequest`), and from the expected fragments of
  `frontend/app/src/shared/api/graphql/utils.test.ts`.
- [X] T018 [P] [US1] Remove `is_protected` from the request of
  `frontend/app/src/entities/nodes/relationships/api/get-relationship-properties-from-api.ts`, from
  `RelationshipProperties` in `frontend/app/src/entities/nodes/relationships/domain/model/relationships.ts`, and the
  "Is protected" row from `frontend/app/src/entities/nodes/relationships/ui/relationship-properties.tsx`.
- [X] T019 [US1] Remove `is_protected` from `NodeAttributeMetadata` and `NodeRelationshipMetadata` in
  `<object>/domain/model/node.ts`, then from every fixture and placeholder object that `pnpm exec betterer ci`
  reports, including `frontend/app/tests/fake/node.ts` and the IPAM placeholder objects in
  `frontend/app/src/entities/ipam/ip-addresses/ui/ip-address-available-create-form-trigger.tsx`,
  `frontend/app/src/entities/ipam/ip-prefixes/ui/ipam-creation-form.tsx` and
  `frontend/app/src/entities/ipam/ip-prefixes/ui/ip-prefix-available-identifier.tsx`.
- [X] T020 [P] [US1] Remove the "Is protected" row from `<object>/ui/metadata/relationship-properties-list.tsx`, and
  its case from `<object>/ui/metadata/relationship-properties-list.test.tsx`.
- [X] T021 [P] [US1] Remove the "is protected" checkbox field from `<object>/ui/metadata/field-metadata-form.tsx`, and
  `_relation__is_protected` from the expected mutation of `<object>/ui/metadata/build-field-metadata-mutation.test.ts`
  and the expected mutation of `<object>/ui/object-details/object-data-display/object-data-display.test.tsx`.
- [X] T022 [US1] In `frontend/app/src/shared/components/form/utils/isFieldDisabled.ts::isFieldDisabled`, remove the
  `isProtected`, `owner` and `auth` parameters and the fallback that uses them: without a decision, return
  `!!isReadOnly`. Stop passing them in `getFormFieldFromAttribute.ts` and `getFormFieldFromRelationship.ts` (same
  folder), and remove the protected cases of `isFieldDisabled.test.ts`, keeping one case that a field without a
  decision is disabled only when read only. The fallback was the only reader of `auth`, so also remove the `auth`
  value from `getFormFieldsFromSchema`, `node-form.tsx`, `core-file-form.tsx` and
  `frontend/app/src/entities/repository/ui/repository-form.tsx`, and the two `getFormFieldsFromSchema.test.ts`
  cases that disabled or enabled a protected field by its owner.
- [X] T023 [P] [US1] Remove the unused `isProtected` prop from `<object>/ui/object-edit/form-field-types.ts` and from
  `frontend/app/src/shared/components/inputs/date-picker.tsx`.
- [X] T024 [US1] Check that `grep -rn -E "is_protected|isProtected|Is protected|is protected" frontend/app/src
  frontend/app/tests --include="*.ts" --include="*.tsx"` returns only generated files, and remove what remains in
  test mocks (for example `getRelationshipDefaultValue.test.ts`, `getFormFieldsFromSchema.test.ts`,
  `getAttributeDefaultValue.test.ts`, `ip-pool-form.test.tsx`, `resolve-relationship-data.test.ts`,
  `node.mappers.test.ts`).

**Checkpoint**: SC-003 holds in the network panel.

---

## Phase 5: Polish & Cross-Cutting Concerns

- [X] T025 [P] In `tests/e2e/objects/test_object_metadata.py`, remove the steps that check and click the
  "is protected" checkbox, and add a test with `read_only_page` that opens the details page of a device, opens the
  lock of a field by its name "Why can't I edit …?", and reads "Read only" and the sentence.
- [X] T026 [P] In `tests/e2e/tutorial/tutorials/test_tutorial_2_data_lineage_and_metadata.py`, remove the steps that
  check and click the "is protected" checkbox, keeping the rest of the tutorial flow.
- [ ] T027 Run the automated checks of [quickstart.md](quickstart.md): `biome ci`, `knip`, `betterer ci`, the Vitest
  folders, and the two end-to-end files with `--pdb`. Then run `uv run invoke docs.validate`.
- [ ] T028 Run the checks on a running stack of [quickstart.md](quickstart.md), steps 1 to 9, and record in the pull
  request what was and was not verified.

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: none.
- **Foundational (Phase 2)**: after T001. T004 needs T002 and T003. T006 needs T005. T009 needs T005, T006, T007 and
  T008.
- **User Story 1 (Phase 3)**: after Phase 2. T013 needs T010. T015 needs T011, T013 and T014. T016 needs T012, T013
  and T014.
- **Protected flag (Phase 4)**: after Phase 3, because T014 removes the last read of `is_protected` in the rows. T024
  runs last in the phase.
- **Polish (Phase 5)**: after Phase 4.

### Parallel Opportunities

- T002, T003 and T005 touch different files.
- T010, T011 and T012 are three test files.
- T017, T018, T020, T021 and T023 touch different files.
- T025 and T026 are two end-to-end files.

## Parallel Example: User Story 1

```text
Task: "T010 Write field-edit-lock.test.tsx"
Task: "T011 Change object-attribute-row.test.tsx"
Task: "T012 Change object-relationship-row.test.tsx"
```

## Implementation Strategy

### MVP First

1. Phase 1 and Phase 2: the rule and the decisions on each field.
2. Phase 3: the lock on the Details card. Stop and check quickstart steps 1 to 7.
3. Phase 4: remove the protected flag.
4. Phase 5: end-to-end tests and the final checks.

### One pull request

The feature ships as one pull request on `bab-advanced-rbac-frontend-ifc-3659`, with no changelog entry and no change
to `docs/` (plan, Complexity Tracking).

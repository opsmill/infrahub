# Implementation Plan: Field lock from permissions

**Branch**: `bab-field-lock-permissions-ifc-3791` | **Date**: 2026-12-18 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `dev/specs/ifc-3791-field-lock-permissions/spec.md`

## Summary

Each attribute row and relationship row of the Details card shows a lock when the user cannot edit the field on the
current branch. The lock opens the reason, then all the permissions of the user on the field, as the variant
"Reason, then all permissions" of the prototype `read-only-access` shows them. The decision of each field comes from
`node_metadata.permissions.fields`, added by #11922, in the request that the details page already sends. The mapper
copies each decision onto its field, as it does for owners and sources. The same pull request removes the protected
flag from the whole frontend.

The change is in the frontend only. It sits on `bab-advanced-rbac-frontend-ifc-3659`, which sits on #11922.

## Technical Context

**Language/Version**: TypeScript 6

**Primary Dependencies**: React 19 with the React Compiler, TanStack Query, `@infrahub/ui` (React Aria), Tailwind
CSS 4, `json-to-graphql-query`, `lucide-react`. No new dependency.

**Storage**: N/A. The feature only reads data.

**Testing**: Vitest in browser mode for the rule, the mapper, the request, the lock and the rows. pytest-playwright
for the end-to-end tests that change ([research.md](research.md), R8).

**Target Platform**: The browsers that the Infrahub frontend supports

**Project Type**: Web application, frontend part

**Performance Goals**: No new request. The details page sends as many requests as before (SC-004).

**Constraints**: The lock stays visible, not revealed on hover. It sits after the value and before the info button
(FR-005).

**Scale/Scope**: The rows of the Details card of the details page of a node. The removal of the protected flag
touches the queries, forms, popovers and tests listed in R7.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| Principle | Result | Reason |
| --- | --- | --- |
| I. Schema-driven integrity | Pass | The request selects fields that the schema of this branch already has. No generated file changes |
| II. Branch-safe by default | Pass | The decisions are relative to the branch, and the rule reads the current branch (R4) |
| III. Type safety | Pass | Typed response and domain types, a typed union for the reason, no `any`, no `as` |
| IV. Test discipline | Pass | Rule, mapper, request, lock, rows, form rule, and end-to-end tests (R8) |
| V. Query performance | Pass | The decisions come in the existing request of the page (R2) |
| VI. Security | Pass | The lock only shows what Infrahub returns. Infrahub still checks every save |
| VII. Simplicity | Pass | One rule, one component, one mapper change. No new entity, no new query |
| Quality gate 5, changelog | Exception | See Complexity Tracking |
| Documentation requirements | Exception | See Complexity Tracking |

**After the design**: Same result.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3791-field-lock-permissions/
├── spec.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── contracts/
│   └── field-permissions.graphql
├── checklists/
│   └── requirements.md
└── tasks.md             # Created by /speckit-tasks
```

### Source Code (repository root)

```text
frontend/app/src/
├── entities/permission/domain/
│   ├── model/permission.ts                          # unchanged
│   └── rules/                                       # new: allows-edit-in-default-branch, allows-edit-in-other-branches, can-edit-field, each with its test
├── entities/nodes/object/
│   ├── api/
│   │   ├── get-object-from-api.ts                   # changed: selects node_metadata.permissions.fields
│   │   ├── get-object-for-editing-from-api.ts       # changed: selects node_metadata.permissions.fields, no permissions.update_value
│   │   └── node.mappers.ts                          # changed: permissions.edit on each field
│   ├── domain/model/node.ts                         # changed: FieldPermissions, no is_protected
│   ├── domain/use-cases/get-object-for-editing.ts   # changed: passes node_metadata to the mapper
│   └── ui/
│       ├── metadata/
│       │   ├── field-edit-lock.tsx                  # new: the lock and its popover
│       │   ├── field-metadata.tsx                   # changed: no lock
│       │   ├── field-metadata-form.tsx              # changed: no "is protected" checkbox
│       │   └── relationship-properties-list.tsx     # changed: no "Is protected" row
│       └── object-details/object-data-display/
│           ├── object-attribute-row.tsx             # changed: renders the lock
│           └── object-relationship-row.tsx          # changed: both rows render the lock
├── entities/nodes/relationships/                    # changed: no is_protected (api, model, properties popover)
├── entities/ipam/                                   # changed: no is_protected in 3 placeholder objects
└── shared/
    ├── api/graphql/utils.ts                         # changed: no is_protected
    └── components/form/utils/                       # changed: canEditField replaces isFieldDisabled
tests/e2e/objects/test_object_metadata.py            # changed: no checkbox steps, new read-only lock test
tests/e2e/tutorial/tutorials/test_tutorial_2_data_lineage_and_metadata.py  # changed: no checkbox steps
```

Each new or changed rule, mapper, request and component keeps or gets its test file next to it (R8).

**Structure Decision**: The rule goes to `entities/permission`, because it reads only a decision and the branch.
The lock goes to `entities/nodes/object/ui/metadata`, next to the other parts of the rows. `shared/` changes only to
remove the protected flag.

## Design

### Loading and mapping

- `getObjectQuery` adds `node_metadata { permissions { fields { field update } } }` on each edge, next to `node`
  ([contracts/field-permissions.graphql](contracts/field-permissions.graphql)).
- `getObject` passes the node and the `node_metadata` of its edge to `mapToNodeObjectWithMetadata`, which sets
  `permissions: { edit }` on each attribute and relationship from that list, `permissions: null` without an entry
  ([data-model.md](data-model.md)).
- `getObjectForEditingFromApi` selects the same `node_metadata`, in place of `permissions { update_value }`, and
  `getObjectForEditing` passes it to the mapper. The forms pass the data of each attribute and relationship to
  `canEditField`, which reads its `permissions.edit`.

### Lock

- `canEditField` is the only rule for whether the field can be edited on the current branch (R4). The forms and the
  lock both use it. The lock's sentence and rows read the two branch facts it is built on.
- The lock component takes the schema and the data of the field, and reads the label with
  `useFieldLabel`, as `FieldMetadata` does.
  It returns nothing for a read-only field, a `null` decision, or when `canEditField` is true (FR-002 to FR-004).
- Otherwise it renders a ghost circle button with `LockIcon`, named "Why can't I edit {field}?", which opens a
  popover with the label, the sentence and the "All permissions" disclosure (R6, data-model texts).
- `ObjectAttributeRow`, `RelationshipOneRow` (with or without a peer) and `RelationshipManyRow` render it before
  their info button. `FieldMetadata` no longer renders a lock (R5).

### Protected flag

- Removed from the requests, types, rows, the edit panel and the form rule, as listed in R7.
- The forms disable a field when `canEditField` returns false, which replaces `isFieldDisabled` and its protected
  fallback.

## Order of work

1. Add the rules, with their test.
2. Select the field permissions, add `FieldPermissions`, and map `permissions.edit`, with the request and mapper
   tests.
3. Add the lock component, with its test.
4. Render the lock in the three rows and remove it from `FieldMetadata`, with the row tests.
5. Remove the protected flag (R7), with the form, popover and fake data tests.
6. Change the two end-to-end tests and add the read-only lock test.
7. Run the checks of [quickstart.md](quickstart.md).

## Risks

| Risk | What reduces it |
| --- | --- |
| Every screen that calls `useGetObject` now also asks Infrahub to compute the field decisions | One list per node, computed in the same request. In Infrahub Community, each decision is the decision of the kind. Check the request time of a details page on a running stack (quickstart step 9) |
| A field name in the decisions differs from the key of the field in the response | Both use the schema name of the field. The mapper test covers a relationship and an attribute |
| The public tutorial and the metadata page still describe the protected flag after this pull request | The external documentation pull request of the feature changes them (R7). Named in the pull request description |
| Removing the protected-flag fallback makes a field editable in a form where it was disabled before | Infrahub refuses the save when the decision denies it. The forms keep disabling a field whose decision refuses the current branch, or that is read only (FR-013) |
| The forms now disable a relationship whose decision refuses the current branch, which they did not do before | FR-013 requires it, and the lock on the Details card shows the same decision |

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
| --- | --- | --- |
| No changelog entry in this pull request | One entry covers the whole Advanced RBAC feature when all its pull requests are in the feature branch | An entry for each pull request would describe parts that users cannot use alone |
| No user documentation in this pull request | The external documentation of the feature is a separate pull request (IFC-3630, as #12112 names it) | Changing the tutorial here would split the documentation of owners across pull requests |

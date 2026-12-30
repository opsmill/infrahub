---

description: "Task list for owners and sources in the node metadata popover"
---

# Tasks: Owners and sources in the node metadata popover

**Input**: Design documents from `dev/specs/ifc-3638-node-metadata-popover/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md), [data-model.md](data-model.md),
[contracts/get-node-metadata.graphql](contracts/get-node-metadata.graphql)

**Tests**: Included. The constitution requires tests with each feature, and [research.md](research.md), R12, lists
them.

**Organization**: Tasks are grouped by user story. All frontend paths are under `frontend/app/`, and
`<object>` stands for `frontend/app/src/entities/nodes/object`.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (US1, US2, US3)

## Rules that apply to every task

- Import React as `import React from "react"` and call `React.useState`, never named imports from `"react"`.
- Import remeda as `import * as R from "remeda"`.
- No `useMemo` or `useCallback`: the React Compiler is on.
- Declare components with `function Foo()`. Prop types are interfaces.
- No `any`, `as` or `!` in new code.
- Comments only for a non-obvious reason, one line. No comment names a ticket, a spec or a task.
- Component tests use bare `// GIVEN`, `// WHEN`, `// THEN` markers, at most one of each per test. A test name
  states the rule it protects.
- Text that users view says "object", never "node".

---

## Phase 1: Setup

**Purpose**: A worktree that builds and a backend to check against

- [X] T001 Install the frontend dependencies of the new worktree with `cd frontend/app && pnpm run setup` (plain `pnpm setup` runs pnpm's own command), then check
  that `frontend/app/src/shared/api/graphql/generated/types.ts` exports `InfrahubNodeMetadata`, `InfrahubOwnership`,
  `InfrahubMetadataNode` and `OwnerOrigin`
- [X] T002 [P] Start a local Infrahub that runs the backend of this branch with the demo data, following the
  prerequisites of `dev/specs/ifc-3638-node-metadata-popover/quickstart.md`, for the manual checks of each story

---

## Phase 2: Foundational

**Purpose**: The data of the popover, the shared row components, and the popover with its new date rows. Every user
story builds on it.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete

### Types

- [X] T003 [P] Add `export const SYSTEM_ACCOUNT_ID = "__system__";` to
  `frontend/app/src/entities/role-manager/domain/model/account.ts`, after the account kinds
- [X] T004 [P] Create `<object>/domain/model/node-metadata.ts` with these types, verbatim from
  [data-model.md](data-model.md):
  `interface LineageMetadataNodes { nodes: NodeCore[]; deletedCount: number }`,
  `Ownership = { status: "not-set" } | { status: "no-owner"; origin: OwnershipOrigin } | { status: "owners"; origin: OwnershipOrigin; owners: LineageMetadataNodes }`,
  and `OwnershipOrigin = { from: "self" } | { from: "profile" | "template" | "parent"; node: NodeCore | null }`.
  Doc comments: `Ownership` is "what applies to the node after inheritance"; `node` is "null when that profile,
  template or parent was deleted"
- [X] T005 Move the dates-only `NodeMetadata` of `node.ts` to `<object>/domain/model/node-metadata.ts` as
  `UserTimestampMetadata`, and add `interface LineageMetadata { ownership: Ownership | null; sources: LineageMetadataNodes }`, with the
  comment "Null where owners do not apply, such as on a branch." on `ownership`, and
  `interface NodeMetadata extends UserTimestampMetadata, LineageMetadata {}`. Proposed
  changes use `UserTimestampMetadata` (depends on T004)

### Loading

- [X] T006 [P] In `frontend/app/src/shared/api/graphql/fragments.ts`, add to `nodeMetadataFragment` the selection of
  [contracts/get-node-metadata.graphql](contracts/get-node-metadata.graphql): `ownership { origin origin_node owners }`
  and `sources`, each metadata node with `id kind display_label hfid is_deleted`. Do not select `state`. Export a
  response type built from the generated types: the dates and the accounts as today, `ownership` as
  `Pick<InfrahubOwnership, "origin">` with `origin_node` and `owners` of `Omit<InfrahubMetadataNode, "__typename">`,
  nullable, and `sources` as a list of the same node type, in `<object>/api/get-node-metadata-from-api.ts`
- [X] T007 Create `<object>/api/node-metadata.mappers.ts` with `mapToNodeMetadata(response)`, which returns
  `NodeMetadata` by the "Mapping rules" table of [data-model.md](data-model.md):
  - `ownership` null → `ownership: null`, with `sources` mapped as usual
  - `origin` null → `{ status: "not-set" }`
  - `origin` set and no owner at all, deleted ones included → `{ status: "no-owner", origin }`
  - `origin` set and at least one owner, deleted or not → `{ status: "owners", origin, owners }`
  - `SELF` → `{ from: "self" }`, dropping `origin_node`. `PROFILE`, `TEMPLATE`, `PARENT` → `{ from, node }`, with
    `node` null when `origin_node` is deleted
  - `OBJECT` → throw an `Error` that names the unexpected origin
  - A metadata node with `is_deleted` false and a `kind` → `NodeCore` with `__typename: kind`. Any other node counts
    in the `deletedCount` of its `LineageMetadataNodes`
  - Keep `owners` and `sources` in the order of the response
  - Never read `state` (depends on T005, T006)
- [X] T008 [P] Create `<object>/api/node-metadata.mappers.test.ts` with one test for each mapping rule in T007: the
  3 rows of the table in [research.md](research.md), R4, a deleted owner, a deleted source, a deleted origin node,
  `OBJECT`, the order of the response, and `ownership: null` (depends on T007)
- [X] T009 Change `<object>/domain/use-cases/get-node-metadata.ts` so that `getNodeMetadata` returns
  `mapToNodeMetadata(nodeMetadata)` and its `GetNodeMetadata` type returns
  `Promise<NodeMetadata>`. Keep the error handling and the "Node metadata not found" error as they are
  (depends on T007)

### Row components

- [X] T010 [P] Create `<object>/ui/metadata/profile-template-badges.tsx` with the profile badge (green, `mdi:shape-plus-outline`)
  and the object template badge (blue, `FileBoxIcon`) that `FieldMetadataPopover` renders inline today, each taking a
  `NodeCore` and linking with `getObjectDetailsUrl`. Change `<object>/ui/metadata/field-metadata-popover.tsx` to use
  them. Its tests in `field-metadata-popover.test.tsx` must pass unchanged
- [X] T011 [P] Names truncate on one line with the full name in their `title` attribute, in
  `<object>/ui/metadata/metadata-node-link.tsx` (a separate tooltip component was built, then removed)
- [X] T012 [P] Create `<object>/ui/metadata/metadata-list.tsx` with `MetadataList` (a `dl` with dividers, `text-xs`)
  and `MetadataRow` (`label`, its parts as `children`), a `react-aria-components` `Disclosure`. Its parts:
  `MetadataRowValue`, a `dd` for a value that opens nothing; `MetadataRowTrigger`, a `dd` with the
  `Button slot="trigger"` and a chevron that turns on `data-expanded`; `MetadataRowPanel`, a `dd` with the
  `DisclosurePanel` under the row, full width, framed `bg-content`. Follow `TableRow` and `DetailCard` of
  `frontend/app/src/pages/proto/metadata-popover/popover-content.tsx` on `bab-proto-lineage-filters` for the classes
- [X] T013 Create `<object>/ui/metadata/metadata-node-link.tsx`: `MetadataNodeLink` takes a `NodeCore` and renders the
  badge of T010 for a profile or a template (`useSchema(node.__typename)`), else the icon of its kind
  (`getSchemaIcon`) and a link to `getObjectDetailsUrl` labelled with `getNodeLabel`, truncated, with a `title`.
  `MetadataNodeName` renders the same icon and name without a link, for use inside a button (depends on T010, T011)
- [X] T014 Create `<object>/ui/metadata/metadata-date-row.tsx`: a `MetadataRow` with a `label` ("Created" or
  "Updated"), a date and an account. It shows `formatDate(date, "relative")`, then " by " and the account linked with
  `getObjectDetailsUrl`, and `formatDate(date, "datetime")` muted on a second line, through `useFormatDate`. The
  account with the ID `SYSTEM_ACCOUNT_ID` shows its `display_label` without a link. A missing date shows "-"
  (depends on T003, T012)

### Popover

- [X] T015 Rewrite `<object>/ui/metadata/node-metadata-popover.tsx`: `NodeMetadataPopover` keeps its button
  ("View node metadata") and renders the `Popover` with a fixed width of 20 rem, limited by the screen width, and
  vertical scrolling. In the same file, a non-exported component calls `useGetNodeMetadata`, shows
  `LoadingIndicator` while pending and `ErrorScreen` on error, then renders `MetadataList` with the "Created" and
  "Updated" rows of T014. Remove `UserLink` and the literal `"__system__"`. The six headers keep importing
  `NodeMetadataPopover` unchanged (depends on T009, T014)
- [X] T016 Rewrite `<object>/ui/metadata/node-metadata-popover.test.tsx` without mocking `useGetNodeMetadata`: mock
  `@/shared/api/graphql/client` as `entities/repository/api/get-repository-names-from-api.test.ts` does, resolve
  `graphqlClient.query` with a response in the API's shape, render `NodeMetadataPopover`, and click "View node
  metadata". Cover: the loading state, the error state, the dates with their accounts and links, and the system
  account without a link (depends on T015)
- [X] T017 [P] Update the popover checks in `tests/e2e/objects/test_object_details.py`,
  `tests/e2e/objects/test_artifact.py`, `tests/e2e/branches/test_branches.py`,
  `tests/e2e/branches/test_branch_details.py` and `tests/e2e/resource-manager/test_resource_pool.py`: replace the
  checks of "Created at", "Created by", "Updated at" and "Updated by" with `get_by_text("Created", exact=True)` and
  `get_by_text("Updated", exact=True)`, including the `to_be_hidden` check of `test_resource_pool.py` (depends on T015)

**Checkpoint**: The popover shows the new date rows on every header, and its data carries the owners and the sources.

---

## Phase 3: User Story 1 - Find who owns a node (Priority: P1) 🎯 MVP

**Goal**: The owner row and its card, with where the owners come from.

**Independent Test**: Open the header popover of a node that takes its owners from a profile, and compare the owners
and their origin with the ones that are set.

- [X] T018 [US1] Create `<object>/ui/metadata/owners-row.tsx`: `OwnersRow` takes an `Ownership` and returns, in a
  `switch` on `status`:
  - `not-set` → a row labelled "Owner" with "-" and no card
  - `owners` → label "Owner" for one owner, "Owners" for several. Value: `MetadataNodeName` for one owner,
    `pluralize(count, "owner")` from `@/shared/utils/string` for several. Card: a heading from `origin`, then one
    `MetadataNodeLink` per owner
  - `no-owner` → "-" for now; T026 replaces it
  - Headings: `self` → "Set directly"; `profile` or `template` → "Inherited from" and the badge of T010;
    `parent` → "Inherited from parent" and a `MetadataNodeLink` to the parent (depends on T013)
- [X] T019 [US1] In `<object>/ui/metadata/node-metadata-popover.tsx`, render `OwnersRow` after the date rows when
  `ownership` is not null, and nothing more when it is null (FR-010) (depends on T018)
- [X] T020 [US1] Add tests to `<object>/ui/metadata/node-metadata-popover.test.tsx` for the acceptance scenarios of
  user story 1 in [spec.md](spec.md): 3 owners in the row and their card in the order of the response, with links, one owner,
  owners from the node, a profile, a template and a parent, nothing set ("-"), and a branch with only the date rows.
  Check that every card is closed when the popover opens again (depends on T019)
- [X] T021 [US1] Add a test to `tests/e2e/objects/test_object_details.py` that sets 2 owners on `atl1-edge1` in its
  branch with `infrahub_client.execute_graphql` and an `InfraDeviceUpdate` mutation with
  `node_metadata: { owners: [...] }`, opens the header popover, checks "2 owners", opens it, and checks "Set on this
  object" and both names (depends on T019)

**Checkpoint**: User story 1 works on its own: users find the owners of a node and where they come from.

---

## Phase 4: User Story 2 - Find where the data of a node comes from (Priority: P2)

**Goal**: The source row and its card.

**Independent Test**: Open the header popover of a node with 2 sources, and compare them with the ones that are set.

- [X] T022 [P] [US2] Create `<object>/ui/metadata/sources-row.tsx`: `SourcesRow` takes `sources`, a
  `LineageMetadataNodes`. No source → "Source" with "-". One source → "Source" with `MetadataNodeLink` and no card.
  Several → "Sources" with `pluralize(count, "source")` and a card that lists one `MetadataNodeLink` per source, with
  no heading
- [X] T023 [US2] Create `<object>/ui/metadata/lineage-metadata-rows.tsx`: `LineageMetadataRows({ lineageMetadata })` renders
  `OwnersRow` then `SourcesRow`, or nothing when `lineageMetadata.ownership` is null. In
  `<object>/ui/metadata/node-metadata-popover.tsx`, render it after the date rows in place of `OwnersRow` (depends on
  T019, T022)
- [X] T024 [US2] Add tests to `<object>/ui/metadata/node-metadata-popover.test.tsx` for the acceptance scenarios of
  user story 2 in [spec.md](spec.md): no source, one repository with its link and no card, 2 sources in the order of the
  response, and a profile or a template with its badge (depends on T023)

**Checkpoint**: User stories 1 and 2 work: owners and sources show in the header popover.

---

## Phase 5: User Story 3 - Tell a decision from a missing owner (Priority: P3)

**Goal**: "No owner", deleted owners, sources and origins.

**Independent Test**: Compare the popover of a node set to no owner, of a node with nothing set, and of a node whose
owner was deleted.

- [X] T025 [US3] In `<object>/ui/metadata/owners-row.tsx`, count the total as `owners.nodes.length + owners.deletedCount`.
  A total of 1 that is deleted shows "Deleted owner" in muted text. The card ends with
  `pluralize(owners.deletedCount, "deleted owner")` when it is above 0. An origin whose `node` is null shows
  "Inherited from a deleted profile", "Inherited from a deleted template" or "Inherited from a deleted parent"
- [X] T026 [US3] In `<object>/ui/metadata/owners-row.tsx`, render `no-owner` as "No owner", with a card that holds
  only the heading of its origin (depends on T025)
- [X] T027 [P] [US3] In `<object>/ui/metadata/sources-row.tsx`, count the total as
  `sources.nodes.length + sources.deletedCount`. A total of 1 that is deleted shows "Deleted source" in muted text with no
  card. The card of several ends with `pluralize(sources.deletedCount, "deleted source")` when it is above 0
- [X] T028 [US3] Add tests to `<object>/ui/metadata/node-metadata-popover.test.tsx` for the acceptance scenarios of
  user story 3 in [spec.md](spec.md) and its deleted edge cases: no owner set on the node, no owner inherited from the
  parent, nothing set, 3 owners of which 1 deleted, a single deleted owner, a deleted template as origin, and deleted
  sources (depends on T026, T027)

**Checkpoint**: All user stories work on their own.

---

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T029 [P] Leave `dev/knowledge/frontend/shared-components.md` unchanged: the rows are specific to the metadata
  popover, not shared components
- [X] T030 Run the frontend gate from `frontend/app/AGENTS.md`: `cd frontend && pnpm exec biome ci .`, then in
  `frontend/app`: `pnpm knip`, `pnpm exec betterer ci` and `pnpm test`. Fix what fails
- [ ] T031 Run `uv run invoke format` and `uv run invoke lint` for the changed browser tests, then the browser tests
  of T017 and T021 with `uv run pytest -c tests/e2e/pytest.ini <test> -s --pdb`
- [ ] T032 Check every step of `dev/specs/ifc-3638-node-metadata-popover/quickstart.md` on the local instance of T002

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies
- **Foundational (Phase 2)**: Depends on T001. Blocks all user stories
- **User Story 1 (Phase 3)**: Depends on Phase 2
- **User Story 2 (Phase 4)**: Depends on Phase 2. T023 places the row after the owner row of T019
- **User Story 3 (Phase 5)**: Depends on the rows of US1 and US2, which it completes
- **Polish (Phase 6)**: Depends on the stories that ship

### Within Phase 2

- T004 → T005 → T007 → T008, T009
- T006 → T007
- T010, T011 → T013
- T003, T012 → T014
- T009, T014 → T015 → T016, T017

### Parallel Opportunities

- T003, T004, T006, T010, T011 and T012 touch different files and can start together
- T008 and T009 can run together once T007 is done
- T016 and T017 can run together once T015 is done
- T022 can start as soon as Phase 2 is done, beside US1
- T027 can run beside T025 and T026

## Parallel Example: Phase 2

```bash
Task: "Add SYSTEM_ACCOUNT_ID to frontend/app/src/entities/role-manager/domain/model/account.ts"
Task: "Create <object>/domain/model/node-metadata.ts"
Task: "Add owners and sources to nodeMetadataFragment in frontend/app/src/shared/api/graphql/fragments.ts"
Task: "Create <object>/ui/metadata/profile-template-badges.tsx"
Task: "Truncate names with a title in <object>/ui/metadata/metadata-node-link.tsx"
Task: "Create <object>/ui/metadata/metadata-list.tsx"
```

## Implementation Strategy

### MVP first

1. Phase 1 and Phase 2: the popover shows the new date rows, and its data carries owners and sources
2. Phase 3: users find the owners of a node
3. Validate with the independent test of user story 1

### Incremental delivery

1. Add user story 2, the sources
2. Add user story 3, "No owner" and deleted owners and sources
3. Polish: inventory, gates, browser tests, quickstart

The pull request holds all three stories, because they share the popover and reach `develop` together through the
feature branch.

## Notes

- Commit only when the user asks. Follow-ups on an open pull request are new commits.
- No changelog fragment in this pull request ([plan.md](plan.md), Complexity Tracking).

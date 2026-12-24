---
description: "Task list for owner and source metadata, Community side, storage option E"
---

# Tasks: Owner and source metadata, and extension points for ownership-based permissions (Community side), storage option E

**Input**: Design documents from `dev/specs/infp-753-rbac-owners-option-e/`

**Prerequisites**: plan.md, spec.md, research.md, data-model.md, contracts/, quickstart.md

**Tests**: included. Each functional requirement of the spec has a check, and the constitution asks for tests with each feature.

**Organization**: tasks are grouped by user story, in the priority order of the spec. No task changes the frontend.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run in parallel (different files, no dependency on a task that is not complete)
- **[Story]**: the user story of the task (US1 to US7)
- Each description names the file that the task changes

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: approvals, names and the test data that all later phases need.

- [X] T001 Get approval for each governance gate of plan.md ("Post-Phase 1 re-check"), and the confirmation of a maintainer that E2E tests through the API meet principle IV of dev/constitution.md and that user story 7 needs no E2E test. Record the results in dev/specs/infp-753-rbac-owners-option-e/plan.md
  - Approved by the maintainer on 2026-11-16. [plan.md](plan.md) records the approval.
- [X] T002 Get the product decisions that the spec lists under "Decisions that product owes": the edition of the owner and source filters (Q-23), the audit of profile changes (D-6), the reference data set and the limits of the success criteria, and the origin node of E-15. Record each answer in dev/specs/infp-753-rbac-owners-option-e/spec.md
  - Answered by the maintainer on 2026-11-16. [spec.md](spec.md) records each answer.
- [ ] T003 Get the decision of the engineering review on the rules that are not decided, and update dev/specs/infp-753-rbac-owners-option-e/spec.md and dev/specs/infp-753-rbac-owners-option-e/research.md with each answer: which pairs of owner changes conflict (FR-030, research R-9), the result of two writes at the same time (FR-032, research R-21), the depth limit of the walk to the parents and the result beyond it (E-16, research R-3), and the audit metadata of an owner change (FR-053). Phase 3 does not start before these decisions
  - Decisions of 2026-11-16: the conflict rule (PD-1), the two writes at the same time (PD-2) and the audit metadata (PD-4) are decided and recorded. Only the depth limit (E-16, PD-3) is open: the engineering review decides it.
- [X] T004 Get the decision of the engineering review on the design for two branches that create the same `LineageSet` vertex (research R-21), and record it in dev/specs/infp-753-rbac-owners-option-e/research.md. Phase 3 does not start before this decision
  - The maintainer made this decision on 2026-11-16: the design is confirmed as built (PD-5). [research.md](research.md), R-21, records it.
- [X] T005 Hold the API review of the names in dev/specs/infp-753-rbac-owners-option-e/contracts/graphql-schema.graphql and dev/specs/infp-753-rbac-owners-option-e/contracts/object-file.md, and update both files with the names that the review fixes
  - The maintainer confirmed the names on 2026-11-16 (PD-6). Both files have the field `name` on `MetadataNodeInput`.
  - Decision of 2026-12-02: `MetadataNodeInput` has no field `name` (T168).
- [X] T006 [P] Create the packages `backend/infrahub/core/ownership/__init__.py`, `backend/tests/unit/core/ownership/__init__.py` and `backend/tests/component/core/ownership/__init__.py`
- [X] T007 [P] Create the reference data set fixture (10,000 devices with 48 interfaces each, a location hierarchy 5 levels deep, 50 account groups) in backend/tests/query_benchmark/ownership/conftest.py
- [X] T008 Measure SC-001 and SC-002 on the reference data set before any change, and record the numbers as "today" in dev/specs/infp-753-rbac-owners-option-e/measurements.md

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: the storage of owner states and the read of stored states. All user stories need it.

**CRITICAL**: no user story work can start until this phase is complete.

- [X] T009 Add the edge types `HAS_NO_OWNER`, `HAS_LINEAGE_SET`, `HAS_TARGET_LINEAGE_SET` and `HAS_OWNER_SOURCE` to `DatabaseEdgeType` in backend/infrahub/core/constants/database.py
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md)): `HAS_NO_OWNER` is removed. "No owner" is a `HAS_OWNER` edge to the `NoOwner` vertex (pull request 1, commit `d7ab34f699`).
- [X] T010 Declare the `LineageSet` and `NoOwner` vertices and the new edges in backend/infrahub/core/graph/schema.py, next to `GraphNodeRelationships` and `GraphAttributeRelationships` (data-model.md, "Graph structure")
- [X] T011 Add a range index on `HAS_NO_OWNER(branch)` in backend/infrahub/core/graph/index.py, next to `owner_branch`
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md)): the three `HAS_NO_OWNER` indexes are removed. The `owner_branch`, `owner_from` and `owner_to` indexes serve the edges to `NoOwner`.
- [X] T012 [P] Create `OwnerState` (`INHERIT`, `OWNERS`, `NO_OWNER`), `OwnerOrigin` (`SELF`, `PROFILE`, `TEMPLATE`, `PARENT`, `NODE`), `HolderKind`, `HolderKey` (`kind`, `attribute`, `identifier`, `direction`), `StoredOwnerState`, `StoredNodeOwnership`, `ResolvedOwnership` and `OwnerReference` as frozen dataclasses and enums in backend/infrahub/core/ownership/models.py
  - `OwnerReference` and the origin value left pull request 1: commit `47ea980e82` (branch `gma-20261117-ifc3626-presquash`) and commit `f3b47495d9` removed them. T152 adds them back. The value was `NODE` from 2026-11-26, and is `OBJECT` since 2026-11-30.
- [X] T013 [P] Create the constants (UUID of the `NoOwner` vertex, depth limit of the parent walk, filter names) in backend/infrahub/core/ownership/constants.py
- [X] T014 Write the query that reads the stored owner state of the node holder for a list of node IDs, with the branch and time filters, in backend/infrahub/core/ownership/queries.py. No edge is inherit, only `HAS_NO_OWNER` is no owner, one or more `HAS_OWNER` are those owners
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md)): only a `HAS_OWNER` edge to `NoOwner` is no owner. A read of owners ends the `HAS_OWNER` edge at a `Node` vertex, so it never returns `NoOwner`.
- [X] T015 Write the queries that set a holder to own owners, to no owner and to inherit in backend/infrahub/core/ownership/queries.py, with the edge changes of data-model.md ("State changes"). A write on a branch hides each owner edge that the branch inherits
- [X] T016 Create the repository that runs the queries and returns frozen dataclasses in backend/infrahub/core/ownership/repository.py
- [X] T017 Create the writer that applies a parsed owner input to one holder inside the transaction of the caller in backend/infrahub/core/ownership/writer.py
- [X] T018 Create the input parser in backend/infrahub/core/ownership/input.py. It accepts an owner as `id`, or as `hfid` with `kind`. It refuses the whole input when an owner is not found, is not an account or an account group, has an unknown kind, has neither an ID nor a kind with an HFID, or has an HFID of the wrong length (FR-003) (moved to pull request 2 on 2026-11-19: commit `f3b47495d9` removed the code from pull request 1, and T152 adds it back)
- [X] T019 [P] Write unit tests for the five refusal cases of FR-003 and for the three values of D-5 (key left out, `null`, `[]`) in backend/tests/unit/core/ownership/test_input.py (moved to pull request 2 on 2026-11-19: commit `f3b47495d9` removed the code from pull request 1, and T152 adds it back)
- [X] T020 [P] Write component tests that set each state on a node on a branch and read it back on that branch and on the default branch in backend/tests/component/core/ownership/test_storage.py (FR-001, FR-002)
- [X] T021 Take a lock for the node in every mutation that writes owners or sources, with `InfrahubMultiLock` of backend/infrahub/lock.py, in `InfrahubMutationMixin` of backend/infrahub/graphql/mutations/main.py (research R-21). Not needed for FR-032: see the check of 2026-11-20 under "Pull Request Split"
  - Closed on 2026-11-20 without code: the database write lock on the node vertex gives FR-032 (provisional-decisions.md, "Decision of 2026-11-20"), and the tests of two open transactions in backend/tests/component/core/ownership/test_lineage_sets.py cover it.
- [X] T022 Run the spike before the first pull request. With plain Cypher queries on this storage and the reference data set, as the benchmark of 2026-11-09 did, measure SC-003 to SC-006, and measure SC-009 and SC-010 with a temporary check that reads the owners that apply. Decide how the owner filter meets SC-003 (research R-6), whether the `HAS_NO_OWNER(branch)` index brings the diff query to the cost of option B, and whether the lookup of a `LineageSet` by its key needs an index. Record the numbers and the decisions in dev/specs/infp-753-rbac-owners-option-e/measurements.md
- [X] T023 If the spike chose an index of the owners that apply, get approval for the new database structure, and add the tasks for its build, its update at each write and its rebuild to dev/specs/infp-753-rbac-owners-option-e/tasks.md before Phase 3 starts (research R-6)

**Checkpoint**: owner states can be stored and read for a node. User story work can start.

---

## Phase 3: User Story 1 - A platform team gives owners to many devices, and anyone filters by owner (Priority: P1)

**Goal**: several owners per node, inheritance through the parent, the owner filter, and owner changes in the diff, the merge and the activity log.

**Independent Test**: on 3,000 devices with 48 interfaces each, set owners on 1,000 devices, then filter by owner and by "no owner". Compare the counts and the owners that the API returns with the expected values.

### Tests for User Story 1

- [X] T024 [P] [US1] Write unit tests for the order of sources of a node (own state, then parent; own owners stop the walk; "no owner" stops the walk) in backend/tests/unit/core/ownership/test_resolution.py
- [X] T025 [P] [US1] Write component tests for the walk to the parents: Parent relationship, hierarchy parent, and a node with both (the Parent relationship wins), and a node at the depth limit and one level beyond it, with the result that the engineering review decided, in backend/tests/component/core/ownership/test_resolver.py (FR-004, D-3, E-16)
- [X] T026 [P] [US1] Write GraphQL tests for scenarios 1 to 9 and 12 to 14 of user story 1 in backend/tests/component/graphql/metadata/test_graphql_node_owners.py, and a test that changes only the owners of a device and reads `updated_at` and `updated_by` of the device and of one interface (FR-053)
  - Done with T026: the tests use the ownership test schema. A rack stands for a device and the devices of a rack stand for its interfaces. Scenario 12 uses a read-only repository.
  - On 2026-12-15, a test-only change removed test_graphql_node_owners.py, because other tests repeat most of its checks. `test_owner_change_updates_the_audit_metadata_of_the_changed_node_only` in backend/tests/component/graphql/metadata/test_node_metadata_owner_input.py reads `updated_at` and `updated_by` (FR-053). `TestNodeSourcesPermissions` in backend/tests/component/graphql/metadata/test_graphql_node_sources.py holds the permission tests, with one mutation that changes the owners and the sources. The cases of backend/tests/component/core/ownership/test_filter.py check the owner filters.
- [X] T027 [P] [US1] Write component tests for the owner filter and the "no owner" filter with pagination and `count` in backend/tests/component/core/ownership/test_filter.py (FR-018 to FR-020) (moved to pull request 2 on 2026-11-19: commit `f3b47495d9` removed the code from pull request 1, and T152 adds it back)
- [X] T028 [P] [US1] Write component tests that show an owner change in the diff with the display labels of the owners added and removed in backend/tests/component/core/diff/merge/test_ownership_diff.py. The diff of an owner change on a device lists one node, and the interfaces show the new owners at the next read (FR-006, FR-029)
- [X] T029 [P] [US1] Write one merge scenario test for each case of FR-030 that needs node owners only (owners set, an owner added, an owner removed, "no owner" set, a node deleted on the branch, an owner group deleted on the branch, a parent changed on the branch) in backend/tests/component/core/diff/merge/test_ownership_merge.py. Each test reads on the branch, in the diff and on the default branch after the merge
- [X] T030 [P] [US1] Write scenario tests for a rebase after both sides changed the same owners, and for two branches merged one after the other, in backend/tests/component/core/diff/merge/test_ownership_rebase.py (FR-030)
- [X] T031 [P] [US1] Write a test that runs two first writes of owners on one node at the same time, and checks that the node has the complete state of one write, in backend/tests/component/core/ownership/test_concurrent_owner_writes.py (FR-032)
  - Dropped on 2026-11-26 by the maintainer, with no new file. `test_two_first_writes_in_open_transactions_create_one_set` and `test_two_writes_of_one_owner_in_open_transactions_create_one_edge` in backend/tests/component/core/ownership/test_lineage_sets.py cover FR-032. Decision of 2026-12-09: the owner queries take no lock, and these two tests are removed (provisional-decisions.md, "Decision of 2026-12-09").
- [X] T032 [P] [US1] Write a test that reads the activity log after a change of owners and again after a rename of the owner group, and compares the display labels of the owners, in backend/tests/component/graphql/queries/test_event_owner_changes.py (FR-031)
- [X] T033 [P] [US1] Write an E2E test that sets owners on a device, reads the inherited owners of an interface, filters by owner and reads the deprecated `owner` field of an attribute, through the `infrahub_client` fixture on the full stack, in tests/e2e/ownership/test_node_owners.py. The test opens no page (user stories 1 and 5)
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-27: E2E tests come with the frontend"): the test file in tests/e2e/ownership/ is removed, because it opened no page and tests/e2e/ is the browser suite. backend/tests/component/graphql/metadata/test_graphql_node_owners.py, test_graphql_owner_field.py and backend/tests/component/core/ownership/test_filter.py cover the same behavior. On 2026-12-15, a test-only change removed the first two files: see T026 and T107.
- [X] T034 [P] [US1] Write a component test that changes the kind of a node with owners and reads the owners after the change in backend/tests/component/core/migrations/schema/test_node_kind_update_owners.py (FR-040)

### Implementation for User Story 1

- [X] T152 [US1] Do this task first in pull request 2. Add back the code and the tests that pull request 1 removed because they had no caller: revert commit `f3b47495d9` (the input parser, `find_ids_by_hfid`, `resolve_field_ownership`, `resolve_target_ownership`, the owner and source filters with their constants and their list query code, and their tests), and reverse commit `47ea980e82` (`OwnerReference`, `OwnershipResolver.resolve_fields` and the field read of the parents). Name the origin of a field that takes the owners of its node `NODE`, not `OBJECT` (decision of 2026-11-26). Adapt the code to the changes that pull request 1 made after these commits, and keep the removal of the query-count asserts of commit `259305a5c8`. This completes the pull request 2 part of T012, T018, T019, T027, T043, T075, T114 and T136
  - Decision of 2026-11-30 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-30: the origin value is OBJECT"): the origin value is `OBJECT`, not `NODE`.

- [X] T035 [US1] Implement the order of sources of a node as a pure function in backend/infrahub/core/ownership/resolution.py (FR-004)
- [X] T036 [US1] Implement the batch read of the owners that apply in backend/infrahub/core/ownership/resolver.py: one read of the stored states and the parents of all requested nodes, then the walk through the Parent relationship and the hierarchy parent (FR-004, FR-017)
- [X] T037 [P] [US1] Create the output types `InfrahubOwnership` and `InfrahubMetadataNode`, the enums `OwnerState` and `OwnerOrigin`, and the input types `MetadataNodeInput` and `NodeMetadataInput` in backend/infrahub/graphql/types/ownership.py, as in contracts/graphql-schema.graphql
- [X] T038 [US1] Create the field resolvers that collect the nodes of one request and call the resolver one time in backend/infrahub/graphql/resolvers/ownership.py. A read of owners needs no view permission on accounts or account groups (FR-016, FR-017)
- [X] T039 [US1] Put the resolver on the GraphQL context in backend/infrahub/graphql/initialization.py
- [X] T040 [US1] Add `ownership` to `node_metadata`, the `node_metadata` input to the create, update and upsert mutations, and the filters `node_metadata__owners__ids` and `node_metadata__owners__isnull` in backend/infrahub/graphql/manager.py
- [X] T041 [US1] Apply the `node_metadata.owners` input after the node is saved, inside the transaction, in `mutate_create`, `mutate_update_object` and `mutate_upsert` of backend/infrahub/graphql/mutations/main.py (FR-013)
  - The create mutations of IP addresses, IP prefixes and repositories do not call `mutate_create`, so they also apply the `node_metadata.owners` input, through the same function as `mutate_create`. Without this change, they ignore the input.
- [X] T042 [US1] Close the owner edges of a node when the node is deleted in `backend/infrahub/core/node/__init__.py` (E-11)
- [X] T043 [US1] Implement the owner filter and the "no owner" filter in backend/infrahub/core/ownership/filter.py, with the approach that the spike chose, and call it from `NodeGetListQuery` in backend/infrahub/core/query/node.py so that it applies before pagination (FR-018 to FR-020) (moved to pull request 2 on 2026-11-19: commit `f3b47495d9` removed the code from pull request 1, and T152 adds it back)
- [X] T044 [US1] Check that a query without owners in its fields or filters runs no owner query (FR-009). Since 2026-11-18, no test asserts a count of queries (commit `259305a5c8`): the benchmarks of T061 measure FR-009, and the pull request text gives their result
  - Done on 2026-11-26. The code check finds no owner read and no source read for such a query. On the reference data set, 8 of the 10 benchmark rows differ from pull request 1 by 5.0% or less, the object file load by 10.3% more and the delete of one interface by 8.9% less, with one run on each commit. See "Pull request 2: cost for a customer with no owners" in [measurements.md](measurements.md).
- [X] T045 [US1] Write the diff query for owner edges with one pattern for each edge type in backend/infrahub/core/diff/query/ownership.py
- [X] T046 [US1] Build one diff property for each holder, with the sorted list of owner IDs as value, in backend/infrahub/core/diff/ownership_differ.py, and the reserved field names in backend/infrahub/core/diff/ownership_fields.py (now in backend/infrahub/core/ownership/fields.py)
- [X] T047 [US1] Call the owner differ from backend/infrahub/core/diff/calculator.py and backend/infrahub/core/diff/query_parser.py
- [X] T048 [US1] Merge owner edges as a set for each holder, edge type and owner in backend/infrahub/core/diff/query/bulk_merge.py, backend/infrahub/core/diff/merger/merger.py and backend/infrahub/core/diff/merger/exclusion_plan.py. Keep the `HAS_OWNER` edges to an owner that the branch deleted (FR-008). Close the owner edges of a node that the branch deleted
- [X] T049 [US1] Report a conflict when the default branch and another branch change the owner state of the same holder, with the rule that the engineering review decided in Phase 1, in backend/infrahub/core/diff/conflicts_extractor.py (FR-030)
- [X] T050 [US1] Resolve the display label of each owner ID of the list, and mark a deleted owner, in `DiffLabelsEnricher` of backend/infrahub/core/diff/enricher/labels.py (FR-029)
- [X] T051 [US1] Record owner changes with the old and new owner IDs in the node changelog in backend/infrahub/core/changelog/diff.py, so that one event is sent for the changed node only (FR-031, E-4)
- [X] T052 [US1] Return the display label of each owner of an owner change, resolved when the log is read, from the activity log query `Events` in backend/infrahub/graphql/queries/event.py (FR-031)
  - Done with T052, also for the `<attribute>__owners` entry: the activity log query adds it from the `owners` property of the payload (see T121), with the display labels, after T117 added the `owners` input of an attribute.
  - Decision of 2026-12-14: the activity log query also adds one `<attribute>__sources` entry, from the `source` or the `sources` property of the payload, with the display labels, because T165 added the `sources` input of an attribute. A deleted source shows as a deleted source.
- [X] T053 [US1] Update `updated_at` and `updated_by` of the node vertex when a mutation changes only the owners or the sources of the node, with the rule of `NodeUpdateMetadataQuery` in backend/infrahub/core/query/node.py, in backend/infrahub/core/ownership/writer.py. The nodes that inherit do not change (FR-053)
- [X] T054 [US1] Add the new edge types to `GraphNodeRelationships`, and declare `HAS_OWNER` and `HAS_SOURCE` in both directions, in backend/infrahub/core/graph/schema.py. Change `NodeDuplicateQuery` in backend/infrahub/core/migrations/query/node_duplicate.py so that it reads the latest edge for each edge type between the node and each other vertex when a node changes kind (FR-040, research R-11)
- [X] T055 [US1] Keep the owners of a node in the object conversion in `ConvertObjectType.mutate` of backend/infrahub/graphql/mutations/convert_object_type.py (FR-040)
- [X] T056 [US1] Regenerate schema/schema.graphql with `uv run invoke schema.generate-graphqlschema` and the frontend GraphQL types with `pnpm codegen` in frontend/app
  - Also ran `pnpm codegen:graphql`, because CI checks the gql.tada files `graphql-env.d.ts` and `graphql-cache.d.ts`. `pnpm exec betterer ci` passed with no new type error.

**Checkpoint**: user story 1 works on its own. A platform team can set, read and filter node owners.

---

## Phase 4: User Story 5 - Existing data, clients and speed stay the same after the upgrade (Priority: P1)

**Goal**: the upgrade changes no result for existing data, except the owners of links, which it closes (D-9), and a report lists the data whose meaning changes.

**Independent Test**: run the report on a fixture that contains each listed case. Upgrade the fixture, then run the existing tests and the query benchmarks.

### Tests for User Story 5

- [X] T057 [P] [US5] Write a migration test on a fixture with repository owners, account group owners and attributes without owners, with a read at a time before the upgrade, in backend/tests/component/core/migrations/graph/test_close_repository_owner_edges.py (FR-036)
- [X] T058 [P] [US5] Write a migration test for an attribute owner written on a branch before the upgrade in backend/tests/component/core/migrations/graph/test_hide_replaced_branch_attribute_owners.py (FR-037)
- [X] T059 [P] [US5] Write a test of the report on a fixture with a repository owner, a relationship whose links have owners, and a value with `is_protected` set, in backend/tests/component/cli/test_ownership_report.py (FR-038)
- [X] T060 [P] [US5] Write GraphQL tests for scenarios 3 to 6 of user story 5 (the `owner` field, the `ownership` block of existing attributes, `is_protected`) in backend/tests/component/graphql/metadata/test_graphql_owner_upgrade.py (FR-015, FR-037, FR-039)
  - An attribute without an owner on a node without owners reads `origin: null` and `origin_node: null`, not `OBJECT`: nothing gives it owners. The existing tests read the same value.
- [X] T061 [P] [US5] Write query benchmarks for SC-001 and SC-002 on the reference data set in backend/tests/query_benchmark/ownership/test_no_owner_overhead.py

### Implementation for User Story 5

- [X] T062 [US5] Write the graph migration that closes the `HAS_OWNER` edges from attributes to repositories and deletes nothing, with the next free number, in backend/infrahub/core/migrations/graph/ (FR-036)
- [X] T063 [US5] Write the graph migration that hides the attribute owner of the default branch that a branch replaced, with the next free number, in backend/infrahub/core/migrations/graph/ (FR-037)
- [X] T064 [US5] Register both migrations and raise `GRAPH_VERSION` in `backend/infrahub/core/graph/__init__.py`
- [X] T065 [US5] Refuse every kind other than an account or an account group as owner, on attributes and on links, in backend/infrahub/core/ownership/input.py and in the property write of backend/infrahub/core/attribute.py (D-4)
- [X] T066 [US5] Write the report queries in backend/infrahub/core/ownership/report.py and the command `infrahub db ownership-report` in backend/infrahub/cli/db.py. The command must run on a database of the release before (FR-038)
- [X] T067 [US5] Mark `is_protected` and its filter as deprecated, without a change of behaviour, in backend/infrahub/graphql/manager.py (FR-039)
  - The change is in `graphql/types/attribute.py` (`AttributeInterface`) and `types.py` (the filters), as research.md says, not in `manager.py`. Since 2026-12-14, the inputs `is_protected` and `_relation__is_protected`, and `RelationshipProperty.is_protected`, are deprecated too, in `graphql/mutations/attribute.py`, `graphql/types/attribute.py` and `graphql/manager.py`.
- [X] T068 [US5] Run the existing permission tests in backend/tests/unit/permissions and backend/tests/component/permissions without changes, and fix every difference (SC-007)
  - The permission tests run with no change to what they check. The three permission checker tests in backend/tests/component/graphql/auth build `GraphqlContext` themselves, so they pass the new required `ownership_resolver`. dev/guidelines/backend/component-design.md requires every collaborator as a required parameter, so the field has no default.

**Checkpoint**: stories 1 and 5 work together (delivery step 1).

---

## Phase 5: User Story 2 - Profiles and object templates give owners to many nodes (Priority: P2)

**Goal**: a profile gives owners that Infrahub reads through the profile. An object template gives owners that the create copies.

**Independent Test**: attach a profile that gives an owner to 3,000 devices. Change the owners that the profile gives, then read the devices, the diff and the activity log. Create a device from an object template, attach a profile, and read the owners of the device.

### Tests for User Story 2

- [X] T069 [P] [US2] Write unit tests for the full order of a node (own state, profiles by priority, template copy, parent) in backend/tests/unit/core/ownership/test_resolution.py (FR-004, D-6)
- [X] T070 [P] [US2] Write component tests for scenarios 1, 2 and 7 to 11 of user story 2 (profile owners, priority, a profile changed after nodes use it, a profile removed) in backend/tests/component/core/ownership/test_profile_owners.py
- [X] T071 [P] [US2] Write component tests for scenarios 3 to 6 of user story 2 (template copy, subtemplates, a template changed after the create) and a test that counts the owner reads for a template with 2 and with 6 components in backend/tests/component/templates/test_template_owners.py (FR-026, FR-027)
- [X] T072 [P] [US2] Write merge scenario tests for a profile changed on a branch and a template changed on a branch in backend/tests/component/core/diff/merge/test_ownership_merge.py (FR-030)
- [X] T073 [P] [US2] Write an E2E test that attaches a profile that gives owners to a device, and creates a device from an object template that gives owners, through the `infrahub_client` fixture, in tests/e2e/ownership/test_profile_template_owners.py. The test opens no page
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-27: E2E tests come with the frontend"): the test file in tests/e2e/ownership/ is removed, because it opened no page and tests/e2e/ is the browser suite. backend/tests/component/graphql/metadata/test_graphql_target_owners.py cover the same behavior.

### Implementation for User Story 2

- [X] T074 [US2] Write the queries that read and write the `LineageSet` that a profile or an object template gives to its nodes, reached by `HAS_TARGET_LINEAGE_SET` with no key, in backend/infrahub/core/ownership/queries.py. A write first reuses a set created by any branch
- [X] T075 [US2] Read the profiles of each requested node with their priority in the batch read of backend/infrahub/core/ownership/repository.py, and apply the order of D-6 in backend/infrahub/core/ownership/resolution.py (FR-025)
  - `resolve_target_ownership` left pull request 1 with commit `f3b47495d9`. T152 adds it back.
- [X] T076 [US2] Add `target_ownership` to `node_metadata` of profiles and object templates, and the `target_owners` input, in backend/infrahub/graphql/manager.py and backend/infrahub/graphql/types/ownership.py. Refuse `target_owners` on other kinds in backend/infrahub/core/ownership/input.py (FR-012)
  - `node_metadata` has one type for all kinds, so `target_ownership` is on that type and is null on a kind that is not a profile or an object template. The refusal in backend/infrahub/core/ownership/input.py came back with T152, so this task does not change that file.
- [X] T077 [US2] Copy the owners that the template and its subtemplates give to the new node and to its components, with a `HAS_OWNER_SOURCE` edge to the template, in the template functions of backend/infrahub/core/node/create.py (`read_template_components`, `read_subtemplates`, `handle_template_relationships`). Read the owners in a fixed number of queries (FR-026, FR-027)
- [X] T078 [US2] Close the "from template" mark when a user writes owners on the holder, and read a holder with the mark as `INHERIT` with the origin `TEMPLATE`, in backend/infrahub/core/ownership/writer.py and backend/infrahub/core/ownership/models.py (D-7)
- [X] T079 [US2] Include the `LineageSet` of profiles and templates in the diff and the merge, under the reserved name `node_metadata__target_owners`, in backend/infrahub/core/diff/ownership_differ.py and backend/infrahub/core/diff/query/bulk_merge.py
- [X] T080 [US2] Add `HAS_TARGET_LINEAGE_SET` and `HAS_OWNER_SOURCE` to the kind change test of backend/tests/component/core/migrations/schema/test_node_kind_update_owners.py, for a profile and for a node created from a template (FR-040)

**Checkpoint**: stories 1, 5 and 2 work. Profiles and templates give owners (delivery step 2).

---

## Phase 6: User Story 6 - Infrahub Enterprise restricts changes by owner, and Infrahub Community restricts nothing (Priority: P2)

**Goal**: one change check that every mutation calls inside its transaction, the "applies to" setting, and the permission report of each node. In Community, nothing is refused.

**Independent Test**: on Infrahub Community, run each kind of change on a node that another team owns, and confirm that Infrahub stores it. Then run the same changes with a test implementation of the change check that refuses one field, and confirm that nothing is written and that the response lists each refused item.

### Tests for User Story 6

- [X] T081 [P] [US6] Write unit tests for the change set collector (fields that the user sent and that changed, both ends of a link, a move, a create, a cascade) in backend/tests/unit/permissions/change_check/test_collector.py (FR-044)
- [X] T082 [P] [US6] Write a test implementation of the change check that records its calls and refuses chosen items, as a fixture in backend/tests/component/permissions/change_check/conftest.py
- [X] T083 [P] [US6] Write component tests for scenarios 1 to 8 of user story 6, with the test implementation, in backend/tests/component/permissions/change_check/test_change_check_calls.py (FR-042 to FR-046)
  - Decision of the implementation: the test schema has no site with devices for scenario 8. The test renames a node whose computed attribute, display label and human-friendly ID come from its name. It also runs the update of a computed attribute, which the recompute of other nodes uses. The check of the rename gets the name only, and the update of the computed attribute makes its own call with that attribute.
- [X] T084 [P] [US6] Write component tests for scenarios 9 to 11 of user story 6 (Community refuses to save an Enterprise value, gives no right to one in the database, and reports the decision for the kind) in backend/tests/component/permissions/test_applies_to.py (FR-047 to FR-049)
  - Decision of the implementation: scenario 11 needs `node_metadata { permissions }`, which T104 adds. So the test of scenario 11 came with T104. It runs a list query of tags through GraphQL, and checks that each tag reports the decision for the kind, with one `report` call for the page. The tests of scenarios 9 and 10 are in the same file.
  - Decision of the implementation: the test of the display label and the human-friendly ID of a permission that applies to owned nodes is in backend/tests/component/permissions/test_display_label.py, next to the tests of the other display labels.
- [X] T085 [P] [US6] Write a test that counts the database queries of a mutation with the Community change check, and a benchmark for SC-008, in backend/tests/query_benchmark/ownership/test_change_check_overhead.py (FR-043)
  - Decision of the implementation: the test that counts the database queries is dropped, because no test asserts a count of database queries (decision of 2026-11-18, commit `259305a5c8`). The unit test of `ChangeCheckCommunity.check` with a database that fails on any use covers FR-043. The benchmark counts the calls of the change check: the requests with a session call it once for each mutation, and the requests without a session do not call it.
  - The benchmark passed once with 20 devices on 2026-12-07. No number of that run is compared. The numbers of SC-008 in [measurements.md](measurements.md) come from the prototype branch.
- [X] T086 [P] [US6] Write a migration test for the `applies_to` migration on a fixture with object permissions on two branches: each permission gets `all_objects`, and its stored human-friendly ID is correct, in backend/tests/component/core/migrations/graph/test_object_permission_applies_to.py (FR-047)
- [X] T087 [P] [US6] Write an E2E test in which a user with update permission on devices updates a device that another group owns, and an administrator saves an object permission with `applies_to: owned_objects`, through the `infrahub_client` fixture, in tests/e2e/ownership/test_community_restricts_nothing.py. Infrahub stores the update and refuses the permission. The test opens no page
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-27: E2E tests come with the frontend"): tests/e2e/ holds browser tests only. Pull request 3 chooses the level of this test.
  - Decision of 2026-12-07 ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-12-07: scope of pull request 3"): no E2E test. The component tests of T083 and T084 cover the same behavior.
  - Done on 2026-12-07 with no E2E test. `test_community_stores_each_kind_of_change_on_a_node_of_another_team` of T083 updates a node that another group owns, and Infrahub stores the update. Its account can change every kind, not only devices. `test_community_refuses_to_save_a_permission_with_an_enterprise_value` of T084 saves an object permission with `applies_to: owned_objects`, and Infrahub refuses it.

### Implementation for User Story 6

- [X] T088 [P] [US6] Create `ItemChange`, `LinkChange`, `OwnerChange`, `MoveChange`, `ChangeSet`, `Refusal` and `ItemPermissions` as frozen dataclasses in backend/infrahub/permissions/change_check/models.py, with the fields of contracts/change-check.md
- [X] T089 [US6] Create the abstract class `ChangeCheck` with the operations `check`, `report`, `validate_permission` and `counted_permissions` in backend/infrahub/permissions/change_check/interface.py
- [X] T090 [US6] Create `ChangeCheckCommunity` in backend/infrahub/permissions/change_check/community.py. `check` returns no refusal and does no database read. `report` returns the decision for the kind. `validate_permission` refuses `applies_to` other than `all_objects`, the action for changing owners and the global permission to manage ownership, with a message that says that the value needs Infrahub Enterprise
  - Decision of the implementation: this task adds only the field `applies_to` (default `all_objects`) to the dataclass `ObjectPermission` of backend/infrahub/core/account.py, so that `validate_permission` and `counted_permissions` can read it. T101 reads the value from the database.
- [X] T091 [US6] Create the collector that builds a `ChangeSet` from the user input and the node changelog in backend/infrahub/permissions/change_check/collector.py. It leaves out profile values, computed attributes, template components, pool allocations and merges (FR-046)
  - Decision of the implementation: since pull request 1, the changelog records a change of the owners of an attribute between one owner and none under `owner`, and other changes under `owners`. The copy of the owners of an object template at a create also records `owner`. So the collector counts an owner change of an attribute only for a holder that the user sent, and `sent_owner_holders` adds the holder of each attribute that the input gives the deprecated `owner` to. A change of the owners of an attribute alone gives an `OwnerChange` and no `ItemChange`.
  - Decision of the implementation: the input of an attribute takes `sources`, and a change of the sources of an attribute is an update of the attribute: it gives an `ItemChange` for the attribute and no `OwnerChange`.
  - Decision of 2026-12-18 (the maintainer), with T164: the input of a relationship also takes `sources`, and a change of the sources of a relationship is an update of the relationship: it gives an `ItemChange` for the relationship and no `OwnerChange`. Before this decision, an update that gave only the sources of a relationship gave no change to check. `test_sources_of_a_relationship_give_an_update_of_the_relationship` in backend/tests/component/permissions/change_check/test_change_check_calls.py covers it.
- [X] T092 [US6] Build one change check for the process with the `_singletons` pattern in backend/infrahub/workers/dependencies.py, next to `build_ldap_auth_service`
- [X] T093 [US6] Call the change check at the end of `InfrahubMutationMixin.mutate_update_object`, and in `_delete_obj` with every node that the cascade removes, in backend/infrahub/graphql/mutations/main.py
  - Decision of the implementation: a mutation whose change set is empty calls no change check, for example an update that sends the stored values again.
- [X] T094 [US6] Call the change check at the end of `_do_create_node`, after the template components, when the mutation passes it to `create_node`, in backend/infrahub/core/node/create.py
- [X] T095 [P] [US6] Call the change check after the write loop of `RelationshipAdd.mutate` and `RelationshipRemove.mutate`, with both ends of each link, in backend/infrahub/graphql/mutations/relationship.py
- [X] T096 [P] [US6] Call the change check in `InfrahubIPPrefixMutation.mutate_delete` in backend/infrahub/graphql/mutations/ipam.py, and in `ConvertObjectType.mutate` as a delete and a create in backend/infrahub/graphql/mutations/convert_object_type.py
  - Changed after the code review: the conversion calls the check for the delete before it deletes the old node, and calls it again for the create after the save of the new node.
  - Decision of the implementation: the create of a conversion gives the fields that the user sent in the mapping. The fields that the automatic mapping adds are not in the set.
- [X] T097 [US6] Raise one error that carries the list of refusals, and give one entry in `errors` for each refused item in `format_graphql_errors` of backend/infrahub/graphql/error_formatter.py, with the pattern of `MultiFieldValidationError` in backend/infrahub/errors/validation.py (FR-045)
- [X] T098 [US6] Add the enum `PermissionAppliesTo` (`all_objects`, `owned_objects`, `objects_without_owners`), the action for changing owners in `PermissionAction`, and the global permission to manage ownership in `GlobalPermissions`, in `backend/infrahub/core/constants/__init__.py`. The `any` action must not include the action for changing owners
  - Decision of the implementation: the change of `PermissionResolver` (the `any` action does not match `hand_over`) comes with this task, with its unit tests.
- [X] T099 [US6] Add the attribute `applies_to` (Text, enum, default `all_objects`) to the object permission, and add it to the human-friendly ID, the uniqueness constraint and the display label (only when it is not `all_objects`), in backend/infrahub/core/schema/definitions/core/permission.py. Then run `uv run invoke backend.generate`
  - Decision of the implementation: the regenerated SDK protocols (`python_sdk/infrahub_sdk/protocols.py`) get `applies_to`. This pull request does not change the `python_sdk` submodule, so the check of the generated files fails on that file until the SDK repository has the change.
- [X] T100 [US6] Write the graph migration that sets `applies_to` to `all_objects` on every object permission on every branch and recomputes its stored human-friendly ID, with the next free number, in backend/infrahub/core/migrations/graph/, and update the lookup of the anonymous role permission in backend/infrahub/core/initialization.py
  - Decision of the implementation: the migration is `m088`. It also runs on each other branch after its rebase. Migration `m062` renders the display label with `all_objects`, because it runs before `m088`. The lookups of an object permission by human-friendly ID in models/infrastructure_edge.py and tests/e2e/data/rbac.py give `all_objects`.
  - Decision of the implementation: `UpdateAttributeValuesQuery` wrote a new value edge on a branch when the stored value was already correct. It now writes nothing in that case, so a second run of `m088` on a branch writes nothing.
- [X] T101 [US6] Read `applies_to` in `AccountObjectPermissionQuery` and `AccountRoleObjectPermissionQuery`, with `all_objects` for a missing value, and add the field to `ObjectPermission`, in backend/infrahub/core/account.py
- [X] T102 [US6] Call `validate_permission` when an object permission or a global permission is created or updated in `CoreObjectPermission` and `CoreGlobalPermission` of backend/infrahub/core/node/permissions.py (FR-048)
- [X] T103 [US6] Drop the permissions that `counted_permissions` refuses when the permissions of an account load in `PermissionManager` of backend/infrahub/permissions/manager.py, so that a stored Enterprise value gives no right (FR-048)
  - Changed after the code review: a stored permission with an Enterprise value that denies stays and denies for every node of its kind and action. Only a permission that allows is dropped. The decision of 2026-11-16 confirms this rule ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-11-16").
- [X] T104 [US6] Add `permissions` to `node_metadata` with the types `InfrahubNodePermissions` and `InfrahubFieldPermission` in backend/infrahub/graphql/types/ownership.py and backend/infrahub/graphql/manager.py, resolved with one `report` call for each page in backend/infrahub/graphql/resolvers/ownership.py (FR-049)
  - Decision of the implementation: a request without an account session gets `permissions: null`, as the permission report of a kind does. Such a request calls no `report`.
  - Decision of the implementation: a name in the `fields` argument that the node does not have gives no entry, and no error. The nodes of a list query on a generic can have different kinds, so a name can exist on some nodes only.
  - A query that does not ask for `permissions` calls no `report`. A component test checks it with a change check that records its calls.

**Checkpoint**: Infrahub Enterprise can supply its own change check. Infrahub Community refuses nothing (delivery step 5).

---

## Phase 7: User Story 3 - A field has its own owners, or no owner (Priority: P3)

**Goal**: own owners and "no owner" on single attributes and relationship fields, from a user, a profile or an object template. The `owner` field of today keeps working.

**Independent Test**: on one server, give own owners to a relationship field without peers, set an attribute to no owner, and reset a field to inherit. Attach a profile that gives owners to one field, and create a server from an object template that gives owners to one field. Read each field in GraphQL and through the `owner` field of today.

### Tests for User Story 3

- [X] T105 [P] [US3] Write unit tests for the order of sources of a field (own state, profile field owners by priority, template copy, node) in backend/tests/unit/core/ownership/test_resolution.py (FR-005)
- [X] T106 [P] [US3] Write GraphQL tests for scenarios 1 to 4 and 9 to 11 of user story 3 in backend/tests/component/graphql/metadata/test_graphql_field_owners.py (FR-010, FR-011). The tests assert no count of database queries (decision of 2026-11-18)
- [X] T107 [P] [US3] Write GraphQL tests for scenarios 5 to 8 of user story 3 (read and write of the deprecated `owner` field with zero, one and two own owners, and `properties { owner }` on links) in backend/tests/component/graphql/metadata/test_graphql_owner_field.py (FR-014, FR-015, FR-007)
  - Scenarios 6 and 7 (read and write of `owner` with two own owners) are not repeated here: `test_deprecated_owner_gives_the_one_own_owner_and_a_write_replaces_the_own_owners` in test_graphql_field_owner_inputs.py covers them.
  - On 2026-12-15, a test-only change removed test_graphql_owner_field.py. `test_deprecated_owner_gives_the_one_own_owner_and_a_write_replaces_the_own_owners` in backend/tests/component/graphql/metadata/test_graphql_field_owner_inputs.py covers the read and the write of `owner`. `test_query_relationship_node_property` in backend/tests/component/graphql/test_graphql_read_rel_query.py reads `properties { owner }` on links as `null`.
- [X] T108 [P] [US3] Write migration tests that rename and remove an attribute and a relationship that have owners, on the default branch and on a branch that is then merged, in backend/tests/component/core/migrations/schema/test_owner_field_migrations.py (FR-041)
- [X] T109 [P] [US3] Write a merge test for two branches that each set the first owners of the same relationship field in backend/tests/component/core/diff/merge/test_ownership_merge.py (FR-032, E-12)
- [X] T110 [P] [US3] Add a case to backend/tests/integration_docker/test_schema_migration.py that renames an attribute with owners and changes the kind of a node with owners on the full stack, then reads the owners (FR-040, FR-041)
  - The case uses the manufacturer kind, whose relationships have an explicit identifier. A kind change with a generated identifier is not tested (open point of the spec).
  - On 2026-12-15, a test-only change removed this case, because component tests make the same checks. No test runs them on the full stack now. `test_owners_of_a_field_follow_a_rename_and_end_with_a_removal` in backend/tests/component/core/migrations/schema/test_owner_field_migrations.py checks the owners after a rename. backend/tests/component/core/migrations/schema/test_node_kind_update_owners.py checks the owners after a kind change: of the node, of a relationship, and of an attribute in `test_fields_keep_their_sources_and_an_attribute_keeps_its_owners_when_the_node_kind_changes`.
- [X] T111 [P] [US3] Write an E2E test that sets own owners on a relationship field without peers, sets an attribute to no owner and resets a field to inherit, through the `infrahub_client` fixture, in tests/e2e/ownership/test_field_owners.py. The test opens no page
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-27: E2E tests come with the frontend"): the test file in tests/e2e/ownership/ is removed, because it opened no page and tests/e2e/ is the browser suite. backend/tests/component/graphql/metadata/test_graphql_field_owners.py and test_graphql_field_owner_inputs.py cover the same behavior.

### Implementation for User Story 3

- [X] T112 [US3] Write the queries that read and write the `LineageSet` of a relationship field, reached by `HAS_LINEAGE_SET` with the key `identifier` and `direction`, in backend/infrahub/core/ownership/queries.py. A write first reuses a set with the same key under the same node, created by any branch
- [X] T113 [US3] Store several `HAS_OWNER` edges and the `HAS_NO_OWNER` edge on an attribute vertex in backend/infrahub/core/query/attribute.py and backend/infrahub/core/attribute.py
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md)): the attribute holds a `HAS_OWNER` edge to `NoOwner` for "no owner", not a `HAS_NO_OWNER` edge.
- [X] T114 [US3] Implement the order of sources of a field in backend/infrahub/core/ownership/resolution.py, and read the field holders in the batch read of backend/infrahub/core/ownership/repository.py (FR-005)
  - `resolve_field_ownership` left pull request 1 with commit `f3b47495d9`, and `OwnershipResolver.resolve_fields` with the field read of the parents left it with commit `47ea980e82`. T152 adds them back.
- [X] T115 [US3] Add `ownership` to every attribute type and every relationship field type in backend/infrahub/graphql/manager.py
- [X] T116 [US3] Return the `ownership` of a relationship without a read of the peers, also when the relationship has no peer, in backend/infrahub/graphql/resolvers/many_relationship.py and backend/infrahub/graphql/resolvers/single_relationship.py (FR-011)
- [X] T117 [US3] Add the `field_owners` and `target_field_owners` inputs to `NodeMetadataInput` in backend/infrahub/graphql/types/ownership.py, the `owners` input next to `value` in backend/infrahub/graphql/mutations/attribute.py, and `target_field_ownership(fields:)` in backend/infrahub/graphql/manager.py. Refuse a field name that is not an attribute or a relationship of the kind in backend/infrahub/core/ownership/input.py
  - The input parser already refused an unknown field name (T152). `target_field_ownership(fields:)` returned nothing for a name that is not a field of the kind, and refused nothing. Decision of 2026-11-26: it refuses that name, with an error that names the field.
  - Decision of 2026-11-26: a `field_owners` or `target_field_owners` entry that leaves out `owners` changes nothing. Before, it set the field to inherit.
- [X] T118 [US3] Write the queries for the owners that a profile or an object template gives to one field (a `LineageSet` with the key `attribute`, or `identifier` and `direction`) in backend/infrahub/core/ownership/queries.py, and copy the field owners of a template at the create in backend/infrahub/core/node/create.py
- [X] T119 [US3] Return the own owner from the deprecated `owner` field when the attribute has exactly one, else null, and replace the own owners on a write, in backend/infrahub/core/attribute.py and backend/infrahub/graphql/mutations/attribute.py. Set the deprecation reason in backend/infrahub/graphql/manager.py (FR-014)
  - The read and the write of `owner` were already done in pull request 1 (`_add_owner_to_query` and `_replace_own_owners`). This task adds the deprecation reason to the `owner` field and to the `owner` input of an attribute.
- [X] T120 [US3] Search for every reader of the latest `HAS_OWNER` edge (known: backend/infrahub/core/query/attribute.py, backend/infrahub/core/diff/enricher/labels.py, backend/infrahub/core/changelog/diff.py; to check: backend/infrahub/core/query/node.py, backend/infrahub/core/query/relationship.py, backend/infrahub/core/query/subquery.py, backend/infrahub/core/query/resource_manager.py) and make each one handle several owners
  - Done with T120: the diff reads the owners of an attribute as one list. `DiffQueryParser` skips the `HAS_OWNER` paths of attributes, `OwnershipDiffer` adds the list, and `BulkMergeOwnershipEdgesQuery` merges the owner edges of attributes as a set. T121 adds the holders with a reserved name only.
  - The write of the deprecated `owner` property goes through `OwnerStateWriteQuery`. In backend/infrahub/core/query/attribute.py, `AttributeDeleteQuery` no longer closes `HAS_OWNER` edges: `NodeOwnerEdgesCloseQuery` closes the owner edges of the attributes of a deleted node.
  - `backend/infrahub/core/query/relationship.py` reads the owner of one link, which keeps one owner (D-9 of 2026-10-22, replaced on 2026-12-01: T159). `backend/infrahub/core/query/resource_manager.py` reads no owner edge.
- [X] T121 [US3] Show field owners in the diff under the reserved names `<relationship>__owners` and `<field>__target_owners` in backend/infrahub/core/diff/ownership_fields.py (now in backend/infrahub/core/ownership/fields.py) and backend/infrahub/core/diff/ownership_differ.py
  - Done with T121: the diff query and the merge query read the `LineageSet` vertices of fields, and the sets with a key that profiles and templates give. `OwnershipDiffer` takes the field name from the schema of the diff branch. A set whose field the schema lacks is not in the diff, and the merge still merges its edges.
  - `MergeExclusionPlanBuilder.build` takes the schema of the source branch, to find the set of a resolved conflict from its reserved name.
  - Closed after the code review: the activity log query adds one `<attribute>__owners` entry to the `attributes` field of an event, with the display labels, from the `owners` property in the `payload` (FR-031).
  - Closed after the code review: the owners of an attribute go on the branch of the attribute. The diff and the merge read the owners of a branch-aware attribute of a branch-agnostic node.
- [X] T122 [US3] Update or remove the `attribute` key of the sets that profiles and templates give, in backend/infrahub/core/migrations/query/lineage_set_attribute.py, called from backend/infrahub/core/migrations/schema/attribute_name_update.py and backend/infrahub/core/migrations/schema/node_attribute_remove.py. Close the edges of the `LineageSet` of a removed relationship in backend/infrahub/core/migrations/schema/node_relationship_remove.py (FR-041)
  - Done with T122: the key of a set is a vertex property that all branches share, so the migration changes no key. For a rename, a set with the new name gets the owners on the branch of the migration, and the old set closes. For a removal, the set closes.
  - The relationship removal closes the sets of the removed side also when the other side keeps the relationship, because the key holds the direction.
  - Closed after the code review: the object conversion also copies the owner state of each attribute that the mapping fills from an attribute of the old node (FR-040).
- [X] T123 [US3] Add a node whose node owners and `interfaces` field owners include the same account group to the kind change test of backend/tests/component/core/migrations/schema/test_node_kind_update_owners.py (FR-040)

**Checkpoint**: single fields have their own owner state (delivery step 3).

---

## Phase 8: User Story 7 - A member of a subgroup gets the roles of its parent groups (Priority: P3)

**Goal**: a setting, off by default, that makes a member of a subgroup count as a member of every group above it. A report lists the users who gain roles.

**Independent Test**: build a group tree with a role on the parent group. Run the report, turn the setting on, and compare what a member of the subgroup can do before and after.

### Tests for User Story 7

- [X] T124 [P] [US7] Write component tests for scenarios 1 to 3 and 5 of user story 7 in backend/tests/component/permissions/test_account_group_tree.py, and run the existing permission tests with groups that have parents (FR-051)
  - Decision of the implementation: the existing permission tests create no group with a parent. They pass with the setting on (`INFRAHUB_SECURITY_ACCOUNT_GROUP_TREE=true`) and with the setting off. The new tests also cover the depth limit and a parent removed on a branch.
  - Decision of the implementation: no test counts the queries of `get_group_ids` (decision of 2026-11-18). A test adds a group after the load and after the first call: the first call returns it and the second call does not. A unit test shows that a session that is not authenticated reads nothing.
- [X] T125 [P] [US7] Write a test of the report on a fixture with a parent group that has a role in backend/tests/component/cli/test_account_group_tree_report.py (FR-052)

### Implementation for User Story 7

- [X] T126 [US7] Add the group tree setting, off by default, to `SecuritySettings` in backend/infrahub/config.py
- [X] T127 [US7] With the setting on, start the permission queries from the direct groups of the account and add the groups above them, in `AccountGlobalPermissionQuery` and `AccountObjectPermissionQuery` of backend/infrahub/core/account.py. Membership counts downward only (FR-051)
  - Decision of the implementation: `fetch_permissions` reads the setting and gives it to the two queries. The queries take `group_tree`, off by default. With the setting off, the text of the two queries is the same as before.
  - Decision of the implementation: the walk follows the `hierarchy` edges from a group to its parent and stops after `database.max_depth_search_hierarchy` levels, as the read of the ancestors of a node does. A step of the walk does not count when a later deleted edge joins the same two vertices, so a parent removed on a branch does not count on that branch. A `NOT EXISTS` subquery makes this check: the form of the prototype (`OPTIONAL MATCH` and `count`) lost rows in Neo4j when the query kept the account after the walk.
  - Changed after the code review: the walk accepts a path only when every group on it is an account group. The hierarchy covers every kind of group, so without this check a user who can create a standard group could put it between their account group and an account group with more roles, and get those roles.
- [X] T128 [US7] Give the account ID and the group IDs of the user, with the groups above them when the setting is on, to the change check in backend/infrahub/permissions/manager.py
  - Changed after the code review: `PermissionManager.get_group_ids` reads the group IDs at its first call. A request that does not ask for them runs no query for them.
- [X] T129 [US7] Write the command `infrahub db account-group-tree-report` in backend/infrahub/cli/db.py. It lists the users who would gain roles, and the roles, and it works with the setting off (FR-052)
  - Decision of the implementation: the report reads the groups of all accounts with two queries, one with the group tree and one without it, not two queries for each account as the prototype did. It lists one row for each account, role and parent group that gives the role, and leaves out a role that a direct group of the account already gives.
- [X] T130 [US7] Regenerate the reference docs with `uv run invoke docs.generate` for the new setting in docs/docs/reference/configuration.mdx

**Checkpoint**: the group tree counts when an administrator turns the setting on (delivery step 6).

---

## Phase 9: User Story 4 - Nodes record their sources (Priority: P4)

**Goal**: several sources per node, on each branch, with a filter by source.

**Independent Test**: create devices with a source, filter devices by that source, and compare the count and the sources that the API returns with the expected values.

### Tests for User Story 4

- [X] T131 [P] [US4] Write GraphQL tests for scenarios 1 to 5 of user story 4 in backend/tests/component/graphql/metadata/test_graphql_node_sources.py (FR-033 to FR-035)
  - Scenario 1 uses 12 nodes and a page of 5 nodes, not 2,000 devices. The count of 2,000 nodes is not tested.
  - A source that a user deletes on the default branch stays in the list of sources, with `is_deleted: true`. The spec does not set this result.
- [X] T132 [P] [US4] Write a merge test that sets two sources on a branch and reads them on the default branch after the merge in backend/tests/component/core/diff/merge/test_sources_merge.py (FR-033)
- [X] T133 [P] [US4] Write an E2E test that creates a device with two sources and filters devices by one source, through the `infrahub_client` fixture, in tests/e2e/ownership/test_node_sources.py. The test opens no page
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-27: E2E tests come with the frontend"): the test file in tests/e2e/ownership/ is removed, because it opened no page and tests/e2e/ is the browser suite. backend/tests/component/graphql/metadata/test_graphql_node_sources.py cover the same behavior.

### Implementation for User Story 4

- [X] T134 [US4] Write the read, the write and the filter of node sources as `HAS_SOURCE` edges from the node vertex in backend/infrahub/core/ownership/sources.py. A source is an account, an account group, a repository, a resource pool, a profile or an object template (FR-033)
  - The read of the sources is part of the read of the stored owner states (`NodeOwnerStateReadQuery`). `sources.py` holds the write, the filter and the function that takes the sources out of the read.
  - The sources of a node are the state of one more holder, `NODE_SOURCES_HOLDER`. So the writer, the diff, the merge and the object conversion use the code of the owners.
- [X] T135 [US4] Add `sources` to `node_metadata`, the `sources` input, and the filter `node_metadata__sources__ids` in backend/infrahub/graphql/manager.py and backend/infrahub/graphql/types/ownership.py. A user with update permission on the kind can change sources (FR-034, D-10)
  - The field also needs a reference in `_build_meta_response` of backend/infrahub/core/node/__init__.py and a resolver in backend/infrahub/graphql/resolvers/ownership.py. The existing update permission check of the mutation covers the change of sources, so no new check is added.
- [X] T136 [US4] Apply the source filter before pagination in `NodeGetListQuery` of backend/infrahub/core/query/node.py (FR-020) (moved to pull request 2 on 2026-11-19: commit `f3b47495d9` removed the code from pull request 1, and T152 adds it back)
  - The filter needs the hint `USING INDEX SEEK source:Node(uuid)` to start from the source ([measurements.md](measurements.md), "Source filter and the list query").
- [X] T137 [US4] Include node sources in the diff, the merge and the changelog under the reserved name `node_metadata__sources` in backend/infrahub/core/diff/ownership_differ.py, backend/infrahub/core/diff/query/bulk_merge.py and backend/infrahub/core/changelog/diff.py (FR-029, FR-031)
  - The diff shows the sources as one `HAS_SOURCE` property of the attribute `node_metadata__sources`. The conflict rule of owner lists and the rule of the rebase apply to it.
  - A change of sources gives the change check one `ItemChange` for the node with the update action ([contracts/change-check.md](contracts/change-check.md)).
- [X] T138 [US4] Copy the `HAS_SOURCE` edges of a node in the kind change and the object conversion. Add two cases to backend/tests/component/core/migrations/schema/test_node_kind_update_owners.py: a node that has the same account group as owner and as source, and a node whose template is the origin of its owners and one of its sources. The node keeps both edges after the change (FR-040, research R-11)
  - The kind change needed no code change: an earlier task declared `HAS_SOURCE` in both directions for the node vertex.
  - Open point, from a read of `core/migrations/schema/node_remove.py` and not from a test: the migration that removes a kind does not close the `HAS_SOURCE` edges from other nodes to the nodes of the kind. These sources then show `is_deleted: true`.

**Checkpoint**: all user stories work (delivery step 4).

---

## Phase 10: Object files (FR-028)

**Purpose**: owners and sources in object files. This phase needs the API review of Phase 1 and changes the Python SDK repository first.

- [ ] T139 Accept `node_metadata` (`owners`, `sources`, `target_owners`) and field `owners` in the object file parser of python_sdk/infrahub_sdk/spec/object.py, with the rules of contracts/object-file.md. Open the pull request on the SDK repository against `infrahub-develop`
  - The code was the local commit `98feb360` of the `python_sdk` submodule ([provisional-decisions.md](provisional-decisions.md), PD-10). On 2026-12-18, the code is in the draft pull request [opsmill/infrahub-sdk-python#1621](https://github.com/opsmill/infrahub-sdk-python/pull/1621) against `infrahub-develop`, not merged.
  - `infrahub_sdk/node/node.py` also changed: a node holds the `node_metadata` input and sends it inside `data`.
  - Not done: the object file page of the SDK documentation does not describe the new keys.
  - Decision of 2026-12-02: the typed form of an object file is `{kind, hfid}`, not `{kind, name}`, and the SDK sends `{kind, hfid}`. Checked on 2026-12-18: the head of #1621 sends a plain name as `{kind: "CoreAccountGroup", hfid: [name]}` and the typed form as `{kind, hfid}`.
- [X] T140 Refuse a plain name that matches both an account and an account group, and resolve the typed form `{kind, name}`, in backend/infrahub/core/ownership/input.py
  - `MetadataNodeInput` got the field `name`, because the object file loader sends each owner through GraphQL. [contracts/graphql-schema.graphql](contracts/graphql-schema.graphql) and [contracts/object-file.md](contracts/object-file.md) record this. The decision of 2026-11-16 confirms the field (PD-6).
  - A plain name of an account that is not also an account group gives "not found", because a plain name is an account group.
  - Decision of 2026-11-26: Infrahub refuses a name without a kind, so the check of a name that matches both an account and an account group is removed. The SDK sends a plain name with the kind of an account group.
  - The lookup by kind with HFID refused a profile and an object template as a source. It accepts them now, because the typed form needs it.
  - Decision of 2026-12-02: `MetadataNodeInput` has no field `name`, so Infrahub has no form `{kind, name}`. The SDK sends `{kind, hfid}` (T168).
  - Checked on 2026-12-18 for pull request 5: no backend change is left. `OwnerInputParser` in backend/infrahub/core/ownership/input.py takes an owner or a source as `{id}` or `{kind, hfid}`. A plain name of an account that is not an account group gives "Owner not found: CoreAccountGroup ['jdoe']", and the test of T141 covers this refusal. Pull request 4 refuses a profile as a source of a node and as a given source.
- [X] T141 Write a test that loads a file with each form of contracts/object-file.md and compares the stored states in backend/tests/component/core/ownership/test_object_files.py
  - Done on 2026-12-18 in pull request 5. The test loads the files through the SDK, as `infrahubctl object load` does, and has 12 cases: a plain name, the typed form with an hfid list or string, left out, `null` and `[]` for owners and sources, the owners of an attribute next to its value or alone, the owners of a relationship without peers, and a profile and an object template with `target_owners`, `target_sources` and the owners and sources of one field. A plain name of an account refuses the node.
  - The cases of `target_sources` and of the sources of a field need the SDK commit of #1629 (T171).
- [X] T142 Write a test that loads an object file with three nodes, with a test implementation of the change check that refuses the second node. The load stops, the first node is stored and the third node is not, in backend/tests/component/core/ownership/test_object_files.py (FR-045)
- [ ] T143 Move the `python_sdk` submodule pointer to the merged SDK commit, as its own commit
  - On 2026-12-18, pull request 5 points `python_sdk` to the head of a draft SDK pull request, in its own commit: first #1621 (`9eef7903b2`), then [opsmill/infrahub-sdk-python#1629](https://github.com/opsmill/infrahub-sdk-python/pull/1629) (`505d6c15`), which is one commit on top of #1621 and adds `target_sources` (T171). The pointer moves to the merged commit after both merge into `infrahub-develop`.

---

## Phase 11: Polish & Cross-Cutting Concerns

**Purpose**: measurements, docs and generated files.

- [ ] T144 [P] Write query benchmarks for SC-003 to SC-006 on the reference data set in backend/tests/query_benchmark/ownership/test_owner_queries.py, with `EXPLAIN` and `PROFILE` checks of each new query, and record the numbers in dev/specs/infp-753-rbac-owners-option-e/measurements.md
  - Open in pull request 1. This pull request holds `test_no_owner_overhead.py` and `conftest.py`, and they pass. The spike test `test_plain_cypher.py` stays on the branch `rbac-owners-option-e-impl-infp-753`. `test_owner_queries.py` writes owners through the GraphQL owner API, and `test_change_check_overhead.py` needs the change check, so a later pull request adds them. The numbers in measurements.md come from the branch `rbac-owners-option-e-impl-infp-753`. This pull request does not measure them again.
- [X] T145 [P] Measure SC-009 and SC-010 again, through the change check, with a test implementation that reads owners. Compare the numbers with the numbers of the spike in dev/specs/infp-753-rbac-owners-option-e/measurements.md
  - After the code review: for 10 nodes or fewer, the resolver reads the nodes, their parents and their profiles with one query (`LineageWalk`). With 100 devices and 4,800 interfaces, the read of the owners in the change check of one update at depth 6 takes 2.6 ms in place of 5.0 ms, and adds 19% to the update in place of 33%. SC-009 is still not met at this size. The numbers of the full size stay open.
- [X] T146 [P] Describe the owner edges, the `LineageSet` and `NoOwner` vertices and the node sources in dev/knowledge/backend/database-schema.md
- [X] T147 [P] Describe the change check, "applies to" and the group tree setting in dev/knowledge/backend/permissions.md, and the call sites of the change check in dev/knowledge/backend/mutations.md
- [ ] T148 [P] Write the user documentation for owners, sources, the deprecations of `owner`, `is_protected`, `source` of attributes and `properties { owner }` of links, the `sources` of attributes and relationships, the relationship input as an object, the removal of link owners, the upgrade report and the group tree setting in docs/docs/, and run `uv run invoke docs.generate`
- [ ] T149 [P] Add one Towncrier fragment for each user-visible change in changelog/ (owners and sources added, `owner` and `is_protected` deprecated, the new setting, and the changes of pull request 1 below), with the `creating-changelog-entries` skill
  - The save of an attribute refuses an owner that is not an account or an account group. A link takes no owner (D-9, decision of 2026-12-01).
  - The graph migration `m087` ends the ownership of attributes by repositories, on every branch. It deletes nothing.
  - The new command `infrahub db ownership-report`.
  - A rebase needs a resolution in favor of the branch for a conflict of an owner list or a source list, as for the value of an attribute. The rebase then writes the list of the branch again, so the branch keeps its own list (decision of 2026-12-11).
  - Pull request 3: the human-friendly ID of an object permission has a fifth value, `applies_to`. A lookup or a reference by the four values of before (for example `hfid: ["*", "*", "view", "6"]` in an object file or a script) no longer finds the permission. Found by the code review of 2026-12-07.
  - Pull request 3: the action `any` of an object permission no longer gives the action for changing owners (`hand_over`).
- [X] T150 Regenerate schema/schema.graphql, schema/openapi.json, the backend generated files and the frontend GraphQL types, and run `uv run invoke docs.validate`
  - Pull request 2 changed only `schema/schema.graphql` and the frontend GraphQL types. The backend generated files, `schema/openapi.json` and the reference docs had no change, and `uv run invoke docs.validate` passed.
  - Done again on 2026-12-07 for pull request 3. The feature commits of pull request 3 already held `schema/schema.graphql`, the frontend GraphQL types, the compose files and the reference docs of the new setting and the new command. The run changed only the gql.tada files of the frontend (`graphql-env.d.ts` and `graphql-cache.d.ts`), which did not have the types of `node_metadata { permissions }`. `schema/openapi.json`, the backend generated files, the REST types of the frontend and the reference docs had no change. `uv run invoke docs.validate` passed. `uv run invoke backend.validate-generated` fails on `python_sdk/infrahub_sdk/protocols.py`, which gets `applies_to`, because this pull request does not change the `python_sdk` submodule (see T099). The checks of that task that come after the SDK protocols had no change when run alone.
- [X] T151 Run `uv run invoke format` and `uv run invoke lint`, then run the E2E tests of tests/e2e/ownership and the scenarios of dev/specs/infp-753-rbac-owners-option-e/quickstart.md on a local stack
  - Done on 2026-11-26 for pull request 2. Format and lint passed with no change. The E2E tests of tests/e2e/ownership gave `4 passed in 137.39s (0:02:17)`. The scenarios 1 to 6 of quickstart.md (user stories 1 to 5) passed, 6 of 6. A test file that is not committed ran the scenarios 1 to 5 on the E2E stack: `5 passed in 131.09s (0:02:11)`. The scenario 6 ran by hand: data with owners on release 1.12.3, then `infrahub db ownership-report` and `infrahub upgrade` with the image of pull request 2. The scenarios 7 and 8 (user stories 6 and 7) belong to pull request 3.
  - Decision of 2026-11-27 ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-11-27: E2E tests come with the frontend"): tests/e2e/ownership/ is removed. The integration Docker test of T110 and the quickstart scenarios are the runs on the full stack.
  - Done on 2026-12-07 for pull request 3. `uv run invoke format` changed nothing, `uv run invoke lint` passed, and `pnpm biome` found nothing (the regenerated gql.tada files are outside its scope). No E2E test ran, because tests/e2e/ownership/ is removed. The scenarios 7 and 8 of quickstart.md passed, 9 of 9 checks, on a stack built from this branch (Compose project `infrahub-pr3`), through GraphQL with a script that is not committed. Scenario 7: a user with update permission on devices updated a device that `dc-emea` owns, Infrahub refused `applies_to: owned_objects` with "The value 'owned_objects' of applies_to needs Infrahub Enterprise" and stored no permission, and each device reported `update: ALLOW` and `delete: DENY`, the decision for the kind. Scenario 8: `infrahub db account-group-tree-report` listed `bob: role emea-device-deleters, from group dc-emea` with the setting off and on. With the setting off, the member of `dc-emea-fra` got `delete: DENY` and the delete of a device was refused. After a restart with `INFRAHUB_SECURITY_ACCOUNT_GROUP_TREE=true`, he got `delete: ALLOW` and deleted the device. Another account, which is not in the subgroup, kept `delete: DENY`. The refusal of `applies_to` has the error code `UNDEFINED_ERROR`, because `EnterpriseRequiredError` is not in the error catalogue.

---

## Dependencies & Execution Order

### Phase Dependencies

- Phase 1 (Setup): no dependency. The approvals and the API review block the pull requests, not the local work. Each decision task blocks the phase that it names.
- Phase 2 (Foundational): needs Phase 1. It blocks all user stories. The spike ends before the first pull request.
- Phase 3 (US1) and Phase 4 (US5): need Phase 2 and the decisions of Phase 1.
- Phase 5 (US2): needs Phase 3.
- Phase 6 (US6): needs Phase 3 for the owners that a create reports. The "applies to" tasks and the change check tasks need only Phase 2.
- Phase 7 (US3): needs Phase 3 and Phase 5.
- Phase 8 (US7): needs Phase 6 for the identity that the change check receives. The setting and the report need no other phase.
- Phase 9 (US4): needs Phase 3 for the diff and merge path.
- Phase 10 (object files): needs the API review, Phases 3, 5, 7 and 9 for the full contract, and Phase 6 for the test of a refused node.
- Phase 11 (Polish): needs the phases that it documents and measures.

### User Story Dependencies

- US1 (P1): no dependency on another story.
- US5 (P1): no dependency on another story. Released with US1.
- US2 (P2): needs the storage and the API read of US1.
- US6 (P2): needs the owners of US1.
- US3 (P3): needs US1, and US2 for the owners that profiles and templates give to a field.
- US7 (P3): independent of the owner stories, apart from the identity for the change check.
- US4 (P4): independent of US2 and US3.

### Within Each User Story

- Write the tests first, and confirm that they fail before the implementation.
- Queries before the repository, the repository before the resolver and the writer, then the GraphQL layer.
- Tasks that change the same file run one after the other.

### Parallel Opportunities

- The tasks marked [P] in one phase change different files.
- After Phase 3: US5, US2, US6 and US4 can run at the same time with separate developers. Each one changes `graphql/manager.py`, so merge often.
- US7 can run at any time after Phase 2, apart from its change check task.

## Parallel Example: User Story 1

```text
Task: "Write unit tests for the order of sources of a node in backend/tests/unit/core/ownership/test_resolution.py"
Task: "Write component tests for the walk to the parents in backend/tests/component/core/ownership/test_resolver.py"
Task: "Write component tests for the owner filter in backend/tests/component/core/ownership/test_filter.py" (moved to pull request 2)
Task: "Write component tests for owner changes in the diff in backend/tests/component/core/diff/merge/test_ownership_diff.py"
```

## Pull Request Split

The pull requests follow the layers, not the phases. Each pull request holds one or more layers. plan.md ("Pull requests") gives the content of each pull request and the reasons. Each task is in one line of this list.

- **No pull request**: T001 to T005, T008, T022, T023, T145, T178. These are the decisions, the API review, the spike and the measures.
- **1. Storage, branch and upgrade**
  - Database layer: T006, T007, T009 to T017, T020, T024, T025, T035, T036, T042, T053, T061, T069 to T071, T074, T075, T077, T078, T105, T112 to T114, T118, T120, T134, T144, T146, T153 to T155
  - Branch layer: T028 to T030, T045 to T051, T072, T079, T109, T121, T132, T137, T156
  - Upgrade: T034, T054, T055, T057 to T059, T062 to T066, T080, T108, T122, T123, T138, T157 to T160
- **2. GraphQL API**: T152 first, then T018, T019, T021, T026, T027, T031 to T033, T037 to T041, T043, T044, T052, T056, T060, T067, T068, T073, T076, T106, T107, T110, T111, T115 to T117, T119, T131, T133, T135, T136, T165, T166, T168, T185
- **3. Permissions**
  - Permission layer: T081 to T104, T147
  - Account group tree: T124 to T130
- **4. Sources from profiles and object templates (FR-054, release 1.13)**: T169 to T177, T187. Decided on 2026-12-11.
- **5. Object files**: T139 to T143. Moved out of pull request 3 on 2026-12-07 ([provisional-decisions.md](provisional-decisions.md), "Decisions of 2026-12-07: scope of pull request 3"). It needs the pull request on the SDK repository and the pull request of the relationship input (T161 to T164).
- **The relationship input as an object, after the pull request on the SDK repository**: T161 to T164. Moved out of pull request 2 on 2026-12-14 (spec, "Session 2026-12-14").
- **Sources that attributes and relationships inherit from their node (FR-055)**: T179 to T184, after T178. The pull request and the release are not decided.
- **Regeneration when the owners or the sources that a query reads change ([IFC-3764](https://opsmill.atlassian.net/browse/IFC-3764))**: T186. The pull request is not decided.
- **User documentation, one pull request after the 5 others**: T148
- **Every pull request**: T149, T150, T151, T167
  - T149: the Towncrier fragments are consolidated. They come in one step when all pull requests are in the feature branch, not in each pull request (decided on 2026-11-17). For pull request 1, the fragments name the refusal of an owner that is not an account or an account group, the graph migration `m087`, the command `infrahub db ownership-report`, and the rule of a rebase on a conflict of owners or sources.
  - T150: the generated files that the pull request changes.
  - T151: format and lint in each pull request. The E2E tests and the scenarios of quickstart.md run when the API exists.

Order:

- Each pull request needs the one before it.
- The object file tasks that change `python_sdk/` are in the pull request on the SDK repository. It merges before pull request 5.
- Inside one pull request, do the tasks in the order of their numbers.

The lock (T021) and its test (T031) are in pull request 2, because the mutation takes the lock.

Check of 2026-11-20: T021 is not needed for FR-032.

- Each write of owners or sources locks the node vertex in the database until the commit, on every branch. So two writes of owners on one node run one after the other, and the second write reuses the set of the first. Decision of 2026-12-08: `Node._update` and `Node.delete` no longer take this lock ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-12-08"). Decision of 2026-12-09: the writes of owners and sources no longer take it either ([provisional-decisions.md](provisional-decisions.md), "Decision of 2026-12-09").
- `test_two_first_writes_in_open_transactions_create_one_set` and `test_two_writes_of_one_owner_in_open_transactions_create_one_edge` in `backend/tests/component/core/ownership/test_lineage_sets.py` cover the case of T031. They are removed on 2026-12-09 with the lock.
- An owner input replaces the whole list (D-5). So a mutation does not read the owners before the save.
- Pull request 2 needs T021 only if a mutation reads the owners before the save and writes a list that it makes from them.
- Decided: T021 on 2026-11-20 and T031 on 2026-11-26. Both are closed.

Decision of 2026-11-20: T021 is closed, and no mutation takes `InfrahubMultiLock` for owners. The database lock on the node vertex stays (provisional-decisions.md, "Decision of 2026-11-20"). Decision of 2026-12-09: the owner queries take no lock (provisional-decisions.md, "Decision of 2026-12-09"). Decision of 2026-11-26: pull request 2 drops T031 (see T031).

## Implementation Strategy

### Delivery by layer

1. Complete the decision tasks and the API review of Phase 1, and the spike of Phase 2.
2. Open the pull requests in the order of "Pull Request Split". Each one holds its layers for all user stories.
3. After pull request 2 (GraphQL API), stop and validate: run the tests of user stories 1 to 5, the query benchmarks and the GraphQL scenarios of quickstart.md for these stories.
4. After pull request 3 (permissions), run the scenarios of quickstart.md for user stories 6 and 7.

### Order of the user stories

The task numbers follow the priorities of the user stories. Inside one pull request, this is the order of the work:

1. US1 and US5: node owners and the upgrade (delivery step 1).
2. US2: profiles and object templates (delivery step 2).
3. US6: the change check and "applies to" (delivery step 5).
4. US3: field owners (delivery step 3).
5. US7: the group tree (delivery step 6).
6. US4: node sources (delivery step 4).
7. Object files, then the polish phase.

Each pull request leaves `stable` and `develop` releasable.

## Notes

- The option E prototype on the dev VM already holds code for many tasks of Phases 2, 3, 5 and 7 (plan.md, files marked "P"). It is not committed. Review each file against the task before reuse.
- The file names of new tests and new modules are proposals. Keep the names of existing files.
- The phases follow the priorities of the user stories. plan.md ("Delivery order") gives the same order. The delivery step numbers of the spec are not in sequence.
- The E2E tests run through the API and open no page. User story 7 has no E2E test, because its setting needs its own stack.
- Graph migration numbers are the next free numbers when the work starts.
- This task list holds no frontend task (spec, "Out of scope"). `pnpm codegen` only regenerates files.
- Commit after each task or logical group. Do not edit generated files by hand.

## Phase 12: Convergence

The decisions of 2026-11-30 and 2026-12-01 (spec, "Session 2026-11-30" and "Session 2026-12-01") have no code yet. Each task names its pull request. Inside one pull request, do the tasks in the order of their numbers: T153 comes first, because the other tasks of pull request 1 use the new names.

- [X] T153 [PR 1] Rename the vertex label `OwnerSet` to `LineageSet`, the edge types `HAS_OWNER_SET` to `HAS_LINEAGE_SET` and `HAS_TARGET_OWNER_SET` to `HAS_TARGET_LINEAGE_SET`, the indexes `owner_set_*` and `target_owner_set_*` to `lineage_set_*` and `target_lineage_set_*`, and the classes, functions, files and tests that carry the name (`GraphOwnerSetNode`, `OwnerSetKeyMigrationQuery`, `owner_set_key_filter`, `GraphCheck.DUPLICATE_OWNER_SETS`, backend/infrahub/core/migrations/query/owner_set_attribute.py, backend/tests/component/core/ownership/test_owner_sets.py), in backend/infrahub/core/constants/database.py, backend/infrahub/core/graph/, backend/infrahub/core/ownership/, backend/infrahub/core/diff/, backend/infrahub/core/query/diff.py, backend/infrahub/core/migrations/, backend/infrahub/database/validation.py, dev/knowledge/backend/ownership.md, dev/knowledge/backend/database-schema.md and dev/knowledge/backend/diff-conflicts.md. No migration, because pull request 1 is not released. The spec documents already use the new names, also in the notes on finished work: `GraphLineageSetNode`, `LineageSetKeyMigrationQuery`, `lineage_set_key_filter`, `GraphCheck.DUPLICATE_LINEAGE_SETS`, backend/infrahub/core/migrations/query/lineage_set_attribute.py and backend/tests/component/core/ownership/test_lineage_sets.py, per plan: changes of 2026-12-01 (missing)
- [X] T154 [PR 1] Store several sources on an attribute: several `HAS_SOURCE` edges from the attribute vertex, through the holder framework of backend/infrahub/core/ownership/, with the write and the read. The single `source` of today is one entry of the list. A profile that sets a value sets the list to the profile alone, and clears it as today. Change backend/infrahub/core/attribute.py, backend/infrahub/core/query/attribute.py and backend/infrahub/profiles/node_applier.py, with component tests, per FR-035, D-10, R-23 (missing)
- [X] T155 [PR 1] Store the sources of a relationship of a node as `HAS_SOURCE` edges from its `LineageSet` vertex (`HAS_LINEAGE_SET`, key `identifier` and `direction`). The first source creates the `LineageSet`. The sources stay when the last peer is removed, and only `null` or `[]` clears them. Change backend/infrahub/core/ownership/queries.py and backend/infrahub/core/ownership/fields.py, with component tests, per FR-035, D-8, R-23 (missing)
- [X] T156 [PR 1] Add the sources of attributes and relationships to the diff, the merge, the conflicts, the rebase and the changelog, with the owner path of R-9. The diff gives the sources of an attribute as a JSON list of the sorted source IDs. Write one test for each merge and rebase case, per FR-029, FR-030, R-23, Constitution II (missing)
- [X] T157 [PR 1] Keep the sources of attributes and relationships in the kind migration and the schema migrations (attribute rename, attribute removal, relationship removal, kind change), with one test for each migration, per FR-040, FR-041, R-11 (missing)
- [X] T158 [PR 1] Add the step of the graph migration `m087` that closes the `HAS_OWNER` edges from `Relationship` vertices on every branch, deletes nothing and prints the number of closed edges, as the step for repositories does. Write a migration test on a fixture with links that have owners, which also reads the owners at a time before the upgrade. Update dev/knowledge/backend/ownership.md, per D-9, FR-036 (missing)
- [X] T159 [PR 1] Stop the owners of links: the save of a link in backend/infrahub/core/relationship/model.py writes no `HAS_OWNER` edge and runs no check of owner kinds, and backend/infrahub/core/query/relationship.py reads no owner of a link. This replaces the note of T120 that a link keeps one owner, per D-9, FR-007 (contradicts)
- [X] T160 [PR 1] Change the section on links in backend/infrahub/cli/db_commands/ownership_report.py from "the upgrade keeps these owners" to a text that says the upgrade removes them, and update the test of T059 in backend/tests/component/cli/test_ownership_report.py, per D-9, FR-038 (contradicts)
- [X] T161 [Relationship input PR] Deprecate `properties { owner }` on links: it returns `null`. Refuse a link owner in a peer input (`_relation__owner`) with an error that points to `owners` on the relationship input. Change backend/infrahub/graphql/types/attribute.py, backend/infrahub/graphql/metadata.py and the relationship mutations, and regenerate schema/schema.graphql, per D-9, FR-015, contracts/graphql-schema.graphql (missing)
  - Decision of 2026-12-14: pull request 2 marks `properties { owner }` and `_relation__owner` as deprecated, because a deprecation breaks no client. The refusal stays in this task.
  - Decision of the implementation: since T159, the read of a link gives no owner, so `properties { owner }` already returns `null` and backend/infrahub/graphql/metadata.py did not change. A peer input with a value in `_relation__owner` refuses the mutation with "Links have no owners. Use `owners` on the relationship input to set the owners of the relationship", at `<relationship>.peer` or `<relationship>.peers`.
- [X] T162 [Relationship input PR] Replace the test of T107 that expects `properties { owner }` on links to give the same result as before the upgrade, with tests of the `null` read and of the refused write, in backend/tests/component/graphql/metadata/test_graphql_owner_field.py, per FR-015, US3/AC8 (contradicts)
  - On 2026-12-15, a test-only change removed test_graphql_owner_field.py (see T107). `test_query_relationship_node_property` in backend/tests/component/graphql/test_graphql_read_rel_query.py reads `properties { owner }` on links as `null`. `test_owner_given_to_a_link_is_not_checked_and_not_stored` in backend/tests/component/core/ownership/test_owner_kinds.py writes a link owner.
  - The `link_owner_in_a_peer` case of `test_input_is_refused_and_creates_nothing` in backend/tests/component/graphql/metadata/test_graphql_relationship_input.py tests the refused write. `test_create_object_with_single_relationship_node_property` in backend/tests/component/graphql/test_mutation_create_relationships.py is removed: it sent a link owner through GraphQL and checked that no owner was stored, and the GraphQL API refuses that input now.
- [X] T163 [Relationship input PR] Remove `field_owners` from `NodeMetadataInput`, and keep `FieldOwnersInput` for `target_field_owners`, in backend/infrahub/graphql/, with GraphQL tests, per plan: changes of 2026-11-30 (contradicts)
  - Decision of 2026-12-14: pull request 2 marks `field_owners` as deprecated, with a reason that points to `owners` next to the value of an attribute.
  - Done with T164: `NodeMetadataInput` has no `field_owners`. The owners of an attribute go next to its value, and the owners of a relationship go in `owners` on the relationship input.
- [X] T164 [Relationship input PR] Make each relationship input an object with `peer` or `peers`, `owners` and `sources`, in one release and with no deprecated copy of the current inputs. The owners and the sources apply to the whole relationship, also when it has no peers. Change backend/infrahub/graphql/types/, backend/infrahub/graphql/manager.py and the mutations, regenerate schema/schema.graphql, and write GraphQL tests, per FR-007, FR-035, contracts/graphql-schema.graphql (missing)
  - Decision of 2026-12-14: `peer: null` removes the peer of a relationship of cardinality one, and `peers: []` removes all peers of a relationship of cardinality many. A null relationship input and `peers: null` refuse the mutation. The `ranges` of `CoreNumberPool` take the same object, with the ranges in `peers`. The pull request merges after the SDK sends the new input.
  - Decision of the implementation: a create, an update or an upsert changes each relationship object back to its peers before the rest of the mutation runs, and gives the owners and the sources of each relationship to the parse of the owner input. A relationship object without `peer` or `peers` changes no peer. `sources: null` on a relationship refuses the mutation, as on an attribute (T165). The input types are `RelationshipOneInput`, `RelationshipManyInput`, their IP prefix and IP address forms, and `NumberPoolRangesInput`. The peer types keep their names.
  - The SDK pull request [opsmill/infrahub-sdk-python#1621](https://github.com/opsmill/infrahub-sdk-python/pull/1621) sends the list form first. When the server refuses it, the SDK reads the input type of `CoreStandardGroupCreateInput.members` and sends the object form again. A local check against this branch, not committed, created and updated nodes with relationships through the SDK, and gave the owners of a relationship from object data.
  - Not in this pull request: the mutation examples in docs/docs, and the frontend inputs other than the reviewers of a proposed change.
- [X] T165 [PR 2] Add a `sources` input next to `value` on each attribute, and a `sources` output on each attribute type and each relationship type, in backend/infrahub/graphql/types/attribute.py and the relationship types, with GraphQL tests, per FR-035, contracts/graphql-schema.graphql (missing)
  - Decision of 2026-12-14: `sources: null` refuses the mutation until FR-055 is done (T182). `sources` accepts the kinds of FR-033 only, and the deprecated `source` accepts any node, as before. The `sources` input of a relationship comes with T164, in the pull request of the relationship input.
- [X] T166 [PR 2] Deprecate the attribute `source` output and input: the output gives the source when the list holds exactly one, else `null`. A write of `source` replaces the list with that one source. When one input gives `source` and `sources`, write `sources` and ignore `source`. Write GraphQL tests, per D-10, contracts/graphql-schema.graphql (missing)
  - Decision of 2026-12-15: when a number pool tracks the value, the output gives that pool (T185).
- [ ] T167 When T149 runs, name these changes in the fragments: the graph migration that closes the owners of links, the deprecated `properties { owner }` of links, the deprecated `source` of attributes, the deprecated inputs of `is_protected` and `is_protected` of links, the `sources` of attributes and relationships with the number pool first on an attribute, and the relationship input as an object, per T149 (partial)
- [X] T168 [PR 2] Remove the field `name` from `MetadataNodeInput`, so an owner or a source is `{id}` or `{kind, hfid}` as in the other inputs that reference a node. Change backend/infrahub/graphql/types/ownership.py and backend/infrahub/core/ownership/input.py, regenerate schema/schema.graphql and the frontend GraphQL types, and change the tests, per the decision of 2026-12-02 in provisional-decisions.md (contradicts)

## Phase 13: Inputs for the sources that profiles and object templates give

The decision of 2026-12-11 (spec, "Session 2026-12-11") names these inputs and outputs. They need the storage of FR-054 (T172 to T177), so they go into pull request 4. The review of the inputs of profiles and object templates can still move them.

- [X] T169 [PR 4] Add the inputs `target_sources` and `target_field_sources` to `NodeMetadataInput`, and the input type `FieldSourcesInput`, in backend/infrahub/graphql/types/ownership.py. Parse them in backend/infrahub/core/ownership/input.py, refuse them on a kind that is not a profile or an object template, and accept in `target_field_sources` only an attribute or a relationship that the profile or the template can set. Write GraphQL tests, per FR-054, provisional PD-21 and PD-22, contracts/graphql-schema.graphql (missing)
- [X] T170 [PR 4] Add the outputs `target_sources` and `target_field_sources(fields:)` to `node_metadata` of profiles and object templates, and the type `InfrahubFieldSources`, in backend/infrahub/graphql/manager.py and backend/infrahub/graphql/types/ownership.py. `fields` refuses a name that is not valid, with an error that names it. Write GraphQL tests, per FR-054, contracts/graphql-schema.graphql (missing)
- [ ] T171 [PR 4] In the pull request on the SDK repository: load `node_metadata.target_sources` from object files, send the `sources` of an attribute or a relationship of a profile or an object template as `node_metadata.target_field_sources`, and refuse `target_sources` on other kinds, per FR-054, contracts/object-file.md (missing)
  - Decision of 2026-12-17: this work goes into a new SDK pull request on top of [opsmill/infrahub-sdk-python#1621](https://github.com/opsmill/infrahub-sdk-python/pull/1621), which holds the object file code for `node_metadata` that this work extends. It does not go into [opsmill/infrahub-sdk-python#1626](https://github.com/opsmill/infrahub-sdk-python/pull/1626), which holds only `applies_to` for pull request 3.

## Phase 14: Storage and use of the sources that profiles and object templates give

Pull request 4 holds the code of the decision of 2026-12-10 (spec, "Session 2026-12-10", FR-054). The rules are provisional values (PD-11 to PD-17) that product has not confirmed. The inputs and outputs are in Phase 13.

- [X] T172 [PR 4] Let the target set of a profile or an object template hold sources: remove the check in `HolderKey` of backend/infrahub/core/ownership/models.py that refuses sources on `HolderVertex.TARGET_SET`, and store the given sources as `HAS_SOURCE` edges from the target `LineageSet` vertices, as the given owners. Write component tests of the write and the read, per FR-054, PD-11 (missing)
- [X] T173 [PR 4] Give the sources of a profile to its nodes in backend/infrahub/profiles/node_applier.py: the given sources, then the profile, on each attribute whose value the profile sets and each relationship whose peers it sets, and on the node as PD-13 says. Each link that the profile adds keeps the profile as `source`. Compare the whole list with the list that the profile gives, not the single `source`. Clear the list when a user changes the value or the peers, or when the profile stops giving them. When two profiles set a value, the profile that wins the value gives the sources. Write component tests, per FR-054, PD-12, PD-13, PD-15 (missing)
  - Decision of 2026-12-17: a relationship gets the list only when the profile gives sources to it. Without given sources, its list stays empty and each link keeps the profile as `source`.
- [X] T174 [PR 4] Give the sources of an object template at the creation, in backend/infrahub/templates/node_applier.py and backend/infrahub/core/node/create.py: the given sources, then the template, on the node, on each attribute whose value the template copies and on each relationship whose peers it copies. Give nothing to a holder that the create gives sources to. An attribute of the template whose value comes from a profile gives the list of that profile. A profile of the node does not replace the sources of a value that the template copied. Later changes of the template do not reach existing nodes. Write component tests, per FR-054, PD-14, PD-15 (missing)
  - Decision of 2026-12-17: the rule of T173 for relationships applies to a relationship whose peers the template copies.
- [X] T175 [PR 4] Refresh the nodes of a profile when the sources that it gives change, in backend/infrahub/profiles/gather.py and backend/infrahub/profiles/models.py. Today the refresh trigger matches only the attributes and relationships of the profile schema, and a change of the owners that a profile gives shows under a reserved name such as `node_metadata__target_owners`, which the trigger does not match. Write a test, per FR-054, PD-16 (missing)
  - The trigger change is in backend/infrahub/profiles/gather.py. A merge or a rebase that changes the given sources refreshes all the nodes of the profile (backend/infrahub/profiles/replay.py).
- [X] T176 [PR 4] Check the diff, the conflicts, the merge and the rebase of the `HAS_SOURCE` edges from the target `LineageSet` of a profile or an object template, as for the owners that they give. `HOLDER_LIST_EDGES` in backend/infrahub/core/ownership/constants.py already holds `HAS_SOURCE`, but nobody checked this case. Write one scenario for each merge and rebase case, per FR-054, FR-029, FR-030 (missing)
- [X] T177 [PR 4] Write component tests through GraphQL for user story 4, scenarios 7 and 8, and for the check of FR-054: remove the profile from the device, and the `description` of the device holds no source, per FR-054 (missing)
- [X] T187 [PR 4] Decide what happens to a source that a user gives next to the profile in the `sources` of an attribute whose value the profile sets, then apply the decision in backend/infrahub/profiles/node_applier.py and backend/infrahub/core/attribute.py. Example: profile P sets `serial`, and a client writes `serial: {sources: [P, A]}`. Today the next update of the node writes `[P]`, because `_apply_profile_to_attribute` compares the single `source` with the profile, and the profile refresh runs the same applier. A change of the value by hand clears the whole list. So A is lost in both cases. PD-12 and PD-18 clear the list that the profile gives, but they do not say what happens to a source that the user gives. The rule of T173 compares the whole list with the list that the profile gives, so it also drops A. A probe test in the review of pull request 2 showed both losses on 2026-12-15. Write component tests, per FR-035, FR-054, PD-12, PD-18 (missing)
  - Decision of 2026-12-17: Infrahub refuses a `sources` list of an attribute that holds a profile, unless that profile sets the value in the same write and the list is the list that the profile gives (spec, "Session 2026-12-17").

## Phase 15: Sources that attributes and relationships inherit from their node

The decision of 2026-12-11 (spec, "Session 2026-12-11", FR-055) has no code yet. The rules are provisional values (PD-18 to PD-20) that product has not confirmed.

- [ ] T178 Get the decisions that FR-055 needs before its code: how Infrahub stores "no source" (PD-19: a `HAS_SOURCE` edge to `NoOwner` or to a new vertex), and the GraphQL shape of the state and the origin of the sources of a field. Both change the database or the GraphQL schema, so they need the approval of the maintainer. Record them in provisional-decisions.md, per FR-055, PD-19
- [ ] T179 [FR-055 PR] Store "no source" as T178 decides: a write of `[]` on an attribute or a relationship stores the mark, and the first "no source" of a relationship creates its `LineageSet`. Today a write of `[]` stores no source edge, which reads as inherit. Make the read of the stored sources in backend/infrahub/core/ownership/sources.py and the diff query in backend/infrahub/core/diff/query/ownership.py tell the mark apart from a source. Write component tests, per FR-055, PD-19 (missing)
- [ ] T180 [FR-055 PR] Read the sources of an attribute or a relationship in the inherit state from its node. The stored state of a node already holds the sources of the node and of each field (backend/infrahub/core/ownership/repository.py), so this needs no new query. The deprecated `source` of an attribute gives a source only from the own list of the attribute, and `null` when the attribute inherits. The node source filter (FR-034) and the `<attribute>__source__id` filter keep matching only the sources stored on the node or on the attribute. Write component tests, per FR-055, user story 4 scenario 9 (missing)
  - Session of 2026-12-15: how the number pool that tracks the value (T185) combines with the sources that an attribute inherits is not decided.
- [ ] T181 [FR-055 PR] Show the source state of an attribute or a relationship in the diff, as the diff shows the owner state, so that inherit, own sources and no source differ, per FR-055, FR-029 (missing)
- [ ] T182 [FR-055 PR] Accept the three source states in the inputs of attributes and relationships: a key left out changes nothing, a list gives own sources, `[]` gives no source and `null` gives inherit. On a node, `null` and `[]` both give no source. Give the state and the origin of the sources of a field in the GraphQL output, in the shape that T178 decides, in backend/infrahub/graphql/types/ownership.py. Write GraphQL tests, per FR-055, PD-20, user story 4 scenario 10 (missing)
- [ ] T183 [FR-055 PR] When a user changes a value or the peers that a profile set, clear the list, so that the attribute or the relationship inherits the sources of its node, in backend/infrahub/core/attribute.py and backend/infrahub/core/relationship/model.py. Write component tests, per FR-055, PD-18 (missing)
- [ ] T184 [FR-055 PR] Write a migration test: an attribute without a source before the upgrade reads the state inherit after the upgrade, and `source` gives `null`. The upgrade needs no graph migration for this, because a holder without source edges already reads as inherit, unless T178 adds a vertex that the upgrade must create, per FR-055, user story 5 scenario 9 (missing)

## Phase 16: Gaps found in the review of pull request 2

The review of pull request 2 on 2026-12-15 found these gaps (spec, "Session 2026-12-15").

- [X] T185 [PR 2] List the number pool that tracks the value of an attribute first in its `sources`, then the own sources, and list a stored source that is the same pool once. A `sources` selection loads the pool, as a `source` selection does. Change backend/infrahub/core/attribute.py, backend/infrahub/graphql/metadata.py and backend/infrahub/graphql/resolvers/ownership.py, change the deprecation reason of `source` and the description of `sources`, regenerate schema/schema.graphql and the frontend GraphQL types, and write tests, per FR-035 (contradicts)
- [ ] T186 Regenerate artifacts, generators and Python computed attributes when the owners or the sources that their query reads change. The `ownership`, `sources`, `target_ownership` and `target_field_ownership` resolvers add the origin node, the owners and the sources to the members of the query group, and the query analyzer records these reads. Tracked in [IFC-3764](https://opsmill.atlassian.net/browse/IFC-3764) (missing)

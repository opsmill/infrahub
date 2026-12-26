# Implementation Plan: Ordered schema changes at rebase, with their records and a rollback

**Branch**: `ajtmccarty/ifc-3692-rebase` | **Date**: 2026-12-22 | **Spec**: [spec.md](spec.md)

**Branches from**: `develop`, which holds the ordered schema changes at merge
([IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623)) and the stored pre-merge result
([IFC-3714](https://opsmill.atlassian.net/browse/IFC-3714)).

**Input**: [spec.md](spec.md) for [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692),
project F3 of the design document
[INFP-719](https://app.notion.com/p/opsmill/INFP-719-Make-schema-migrations-visible-402228b830258193b43ed097d965f633).

## Summary

A schema owner rebases a branch so that it holds the default branch's schema and data and keeps
its own changes. Today the rebase combines the branch's schema loads into one calculation, records
nothing, and leaves a moved branch when it fails after its first write.

This plan changes the rebase as follows:

- A rebase runs one step for each schema change: first the default branch's schema changes on the
  nodes that the branch created or changed, then the branch's own schema changes on the nodes that
  the default branch and the global branch gained after `branched_from`. Each step has its own
  timestamp and runs its migrations. A step of the branch also writes the schema differences that
  its operations cause.
- The rebase runs the classes of the merge: the planner, the reader of the pre-merge calculation,
  the gate, the application repository, the step runner, the step applier and the rollback
  handler. Where a rebase differs from a merge, the class takes a collaborator or a value, and the
  rebase passes its own ([contracts/internal-interfaces.md](contracts/internal-interfaces.md)).
  The combined calculation leaves the rebase.
- A rebase with steps is one application of the type `rebase`. A branch holds at most one, the
  latest. A new query returns it.
- Every rebase moves the edges of the branch in batches, and stores the start time of each edge
  that it moves in a temporary edge property. A failed rebase deletes the writes of its steps,
  restores the start times, `branched_from` and the status, and closes its application as
  `rolled_back`. A rebase with no step runs the same passes and records no application.
- An application names the branch that its schema changes come from and the branch that they are
  applied to, in `source_branch` and `target_branch`. The field `branch` of an application is
  renamed to `target_branch`.
- The branch is `NEED_REBASE` from the start of a rebase until it ends. Two new properties of the
  branch record that a rebase started and which status the branch had. A rebase that stopped is
  ended by the next rebase of the branch or by the recurring merge watcher.
- Three defects are fixed with it: the read of an attribute whose kind the branch changed
  (FR-015), the rename of an attribute after a value change on the branch (FR-016), and the update
  of a diff after the default branch removed a kind that has relationships (FR-004).

## What a rebase does, in order

Every rebase follows this order. A rebase with no step on either side skips the parts marked
"with steps".

1. The worker takes the rebase lock of the branch. The lock has no expiry and its token names the
   worker. A rebase is refused while an active worker holds the lock. It is also refused while an
   apply of a staged schema change of the branch is not finished, because the recovery of that apply
   rolls back edges that a rebase moves. Before it takes the lock, the worker deletes the two
   diff-update locks of the branch when their holder is not an active worker, because a stopped
   rebase can hold them. A rebase that an upgrade runs also deletes the global graph lock and the
   global schema lock then, because no worker runs the task that deletes the locks of a stopped
   worker.
2. If `rebase_started_at` is set on the branch, an earlier rebase stopped. The worker ends it
   first ([research.md](research.md), R8): it deletes the global graph lock and the global schema
   lock when their holder is not an active worker, then takes the global graph lock while it ends
   that rebase. It then removes the application of the earlier rebase
   of the branch.
3. The worker saves the status `NEED_REBASE`, `rebase_started_at` and `status_before_rebase`, and
   sends the refresh of the branches. The other workers replace their cached status and reload no
   schema, because the stored schema hash of the branch is unchanged.
4. The worker updates the diff of the branch. The rebase time is the end time of the diff, as
   today. When another update of the diff was in progress, the diff can end before the rebase
   started; the worker then requests the update once more.
5. The gate reads the plan at the rebase time and stops at the first refusal: a refused step or a
   rename rule, then the conflict rule of FR-003, then the validations of FR-013. A refusal closes
   an application as `refused`, restores the status and clears `rebase_started_at`. With steps,
   an accepted plan creates the application `running`, with its steps `waiting` and the
   validation records of each step. With no step, the gate creates no application.
6. Under the global graph lock, which the worker holds until step 11:
   - with steps, the worker resolves both node sets;
   - the worker moves the edges of the branch in batches, each batch in its own transaction. For
     each edge that is open at the rebase time, a batch stores the start time of the edge and
     sets it to the rebase time. The edges that the branch closed before the rebase time are not
     changed here;
   - one transaction then moves `branched_from` and retires the agnostic fields that the default
     branch removed. The status stays `NEED_REBASE`, and the stored schema hash of the branch
     stays unchanged.
7. With steps: the default branch's steps run, then the branch's steps, each at its own
   timestamp.
8. With steps: the worker reads the stored schema of the branch with validation and compares it
   with the final schema of the plan. A difference fails the rebase.
9. With steps, the first closing transaction: the changes to the stored schema changes of the
   branch (moved names, removed operations, new versions) and the application `applied`. The
   branch stays `NEED_REBASE`.
10. In batches, the worker deletes the edges that the branch closed before the rebase time and
    the vertices that this leaves with no edge, then removes the stored start times.
11. Second closing transaction: status `OPEN`, the new schema hash, and the two properties
    cleared. The worker releases the lock.
12. The second refresh of the branches (today's `BranchRebasedEvent`), `migrate_branch` and the
    other events and tasks run as today.

A rebase can roll back until its last write that can be undone:

- With steps, a failure between step 6 and step 9 rolls the rebase back
  ([research.md](research.md), R7). After step 9 the rebase is finished, not rolled back.
- With no step, a failure before the transaction that moves `branched_from` restores the start
  times and the status. After that transaction the rebase is finished, not rolled back.

A rolled-back rebase leaves the branch as it was.

## Technical Context

**Language/Version**: Python, the versions in `dev/guidelines/backend/supported-python-versions.md`

**Primary Dependencies**: FastAPI, Graphene, Pydantic 2, Prefect, the Neo4j driver; no new
dependency

**Storage**: Neo4j. The changes are:

- the property `branch` of an application renamed to `target_branch`, and `source_branch` set
  for a rebase ([research.md](research.md), R14);
- an index on `SchemaChangeApplication(target_branch)`;
- a temporary property on the edges of a branch during a rebase;
- an edge from an application to the schema changes that it owns (FR-010);
- two properties on the `Branch` vertex.

No graph migration is expected: a new index needs none
(`dev/knowledge/backend/database-indexes.md`), and a missing property reads as null. A test of PR 3
confirms this for the `Branch` vertex. The renamed property gets no migration
either: the type `InfrahubSchemaChangeApplication` is in the GraphQL schema of `develop` and not
in the one of `stable` (read on 2026-12-22), and a database of `develop` needs no migration.

**Testing**: pytest. Unit tests for the parts that need only in-memory inputs, component tests
against Neo4j for the rebase, the rollback, the refusals and the records, functional tests for the
mutations and the query, and integration tests with the full stack in
`backend/tests/integration/schema_lifecycle/` (Constitution IV: schema migrations need them).

**Target Platform**: Linux server (API workers and task workers)

**Project Type**: web service (backend, and one command; no front end or SDK change). The command
`infrahub upgrade --rebase-branches` writes a heartbeat in the cache while it rebases the branches, so
that a running worker keeps the locks of the command. When the command cannot write its first heartbeat
within 15 seconds, it rebases no branch and exits with code 1.

**Performance Goals**: no rebase has a limit from the memory of one transaction. Every rebase
stores and removes the start times, so a rebase with no schema change takes longer than today's
(SC-008, changed by decision 9). Run 4 of the specification measured both in one transaction: the
graph rebase that stores start times took 25% to 30% longer than today's, and the removal pass
53% to 61% of today's graph rebase. "PR 3" below gives the times of the passes in batches.

**Constraints**:

- Every refusal happens before any write to the data of the branch (FR-002, FR-004, FR-013).
- Every pass over the edges of a branch is in batches of 10,000 edges, each batch in its own
  transaction: the move, the restore pass, the deletion of the closed edges and the removal pass.
  None has a limit from the memory of one transaction ([research.md](research.md), Point 8).
  Today's graph rebase runs in one transaction and fails at 400,000 edges in the test container
  (run 4).
- A branch is `OPEN` only when none of its edges holds a stored start time, because a merge
  copies every property of a branch edge (`core/diff/query/bulk_merge.py`).

**Scale/Scope**: one new package, `backend/infrahub/core/rebase/`, which holds the order of a
rebase, the passes over the edges of a branch and the rebase's implementation of each
collaborator; a new value or collaborator on eight classes of the merge and on the state reader
of the staged apply; the rename of one field of an application; three defect fixes; one GraphQL
query; changes to `BranchRebase`, `BranchDelete` and the merge watcher.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

- **I. Schema-Driven Integrity**: pass. The plan is complete and validated before any write, and
  the stored schema of the branch is validated after the last step (step 8). No generated file is
  edited by hand; `schema/schema.graphql` and the front end types are regenerated for the new
  query.
- **II. Branch-Safe by Default**: pass.
  - The steps write on the rebased branch and on the global branch only, and the rollback covers
    both.
  - FR-015 applies the edge order of this principle (`branch_level DESC, from DESC, status ASC`)
    to a read that leaves the status out.
  - A rebase followed by a merge is tested for each accepted scenario (SC-005).
  - The removal of the earlier application and of a stored start time is a deletion of records
    that are not versioned data, which the principle allows.
- **III. Type Safety & Explicit Contracts**: pass. The GraphQL contract is in
  [contracts/schema-change-rebase.graphql](contracts/schema-change-rebase.graphql), and the
  internal interfaces in [contracts/internal-interfaces.md](contracts/internal-interfaces.md).
  Every new query returns a typed result.
- **IV. Test Discipline**: pass. See "Testing" above and [quickstart.md](quickstart.md). No
  browser test, because the feature has no front end.
- **V. Query Performance & Efficiency**: pass. The applications of a branch are selected through
  the new index. Each pass over the edges of a branch starts from the index on the `branch`
  property of each edge type, and runs in batches.
- **VI. Security & Input Boundaries**: pass. The new query requires an authenticated account, as
  `InfrahubSchemaChangeMergeApplication` does. A refusal text holds no value of an object.
- **VII. Simplicity & Maintainability**: pass. The rebase runs the classes of the merge and adds
  no second class for a part that a merge has ([research.md](research.md), R2). Each collaborator
  that a merge class gains has two implementations, the merge's and the rebase's.

Re-check after Phase 1: pass. The design added no part that the check above does not cover. The
governance items that need the owner's approval are listed under "Governance".

## Governance

Items that `AGENTS.md` and `backend/AGENTS.md` list as "ask first":

- New database index on `SchemaChangeApplication(target_branch)`:
  [IFC-3692](https://opsmill.atlassian.net/browse/IFC-3692) names an index on the branch of an
  application.
- The field `branch` of `InfrahubSchemaChangeApplication` renamed to `target_branch`, in the
  graph and in the GraphQL schema: proposed by the owner on 2026-12-22 (decision 10).
- Two properties on the `Branch` vertex: approved by the owner on 2026-12-22 (decision 6).
- New GraphQL query `InfrahubSchemaChangeRebaseApplication`: approved by the owner on 2026-12-22
  (decision 5).
- Temporary edge property and the edge from an application to the schema changes that it owns:
  listed in the specification ("Governance gates crossed"). The owner approved the names
  `rebase_previous_from`, `branch-rebase` (lock namespace) and `branch-rebase-end-stopped`
  (workflow) on 2026-12-24. The name of the edge, `OWNS_SCHEMA_CHANGE`, is not approved yet;
  [data-model.md](data-model.md) proposes it.

## Project Structure

### Documentation (this feature)

```text
dev/specs/ifc-3692-replay-migrations-on-rebase/
├── spec.md
├── idea-brief.md
├── plan.md              # This file
├── research.md          # Decisions, with the code and the runs behind each
├── data-model.md        # Records, properties, statuses
├── quickstart.md        # How to verify the feature
├── contracts/
│   ├── schema-change-rebase.graphql
│   └── internal-interfaces.md
└── tasks.md             # Written by /speckit-tasks
```

### Source Code (repository root)

```text
backend/infrahub/core/rebase/                     # new package
├── orchestrator.py          # the order of a rebase (steps 1 to 11)
├── graph_rebaser.py         # the move, the restore, the deletion and the removal, in batches
├── branched_from_mover.py   # the transaction that moves `branched_from`
├── state_store.py           # the status and the two properties of the branch
├── gate.py                  # whether a rebase runs or stopped, and each refusal
├── refusals.py              # the texts of the refusals
├── rebase_locker.py         # the rebase lock of a branch
├── deletion_guard.py        # holds the rebase lock during the deletion of a branch
├── refresh_announcer.py     # tells the other workers to read the branches again
├── branch_changes_reader.py # the changes of the branch that the events of a rebase use
├── conflict_checker.py      # the conflict rule until PR 4, which moves it to conflict_gate.py
├── combined_schema.py       # the combined calculation until PR 4, which deletes it
├── conflict_gate.py         # the rule of FR-003, as a DataConflictGate
├── scope_resolver.py        # the node sets of FR-006
├── validation_recorder.py   # writes the validation records on the steps
├── schema_difference_saver.py    # saves the schema differences of a step of the branch
├── final_check.py           # stored schema against the final schema of the plan
├── completion.py            # stored schema changes of the branch, application `applied`
├── rollback_parts.py        # graph reverter and state restorer of the shared rollback handler
├── stopped_rebase_ender.py  # ends a stopped rebase: roll back, finish, or restore the status
├── stopped_rebase_scanner.py    # submits one task for each stopped rebase, for the watcher
├── protocols.py             # the collaborators that the unit tests replace
├── constants.py             # the lock namespace, the batch sizes, the grace period of an upgrade
└── factory.py               # builds the components for the flow, the watcher and the mutation

backend/infrahub/core/branch/
├── tasks.py                 # rebase_branch, rebase_branch_during_upgrade, end_stopped_rebase
└── models.py                # Branch: rebase_started_at, status_before_rebase

backend/infrahub/core/query/branch.py             # the batch queries of the four passes
backend/infrahub/core/diff/update_requester.py    # requests a diff again when it ends too early
backend/infrahub/core/query/node.py               # FR-015
backend/infrahub/core/migrations/query/attribute_rename.py   # FR-016
backend/infrahub/core/diff/enricher/labels.py     # removed kind with relationships

backend/infrahub/core/merge/                      # changed, behaviour of a merge unchanged
├── schema_plan_builder.py   # reads at the time that its caller gives
├── schema_gate.py           # advice text as a value; one recorder of the validation, with
│                            # the merge's implementation beside it
├── schema_step_applier.py   # target branch, final check and completion as collaborators
└── rollback_handler.py      # graph reverter and state restorer as collaborators

backend/infrahub/core/schema_change/
├── models.py                         # SchemaChangeApplication: branch renamed to target_branch
├── merge_application_repository.py   # application type and branch property as a value
├── before_merge/reader.py            # takes the time of the reading, gives it to the plan builder
├── replay/step_runner.py             # schema saver and step migrator as collaborators
├── replay/renamed_kind_node_detector.py   # the changes of the branch that count, as a value
├── staging/apply_state.py            # lock namespace as a value
├── kind_node_change_repository.py    # read of changed peers
├── queries/branch_deletion.py        # FR-012
├── rebase_updater.py                 # runs in the first closing transaction
└── enums.py                          # description of the type rebase

backend/infrahub/core/graph/index.py              # index on SchemaChangeApplication(target_branch)
backend/infrahub/graphql/
├── types/schema_change.py            # target_branch; descriptions that name the rebase
├── queries/schema_change.py          # InfrahubSchemaChangeRebaseApplication
├── resolvers/schema_change.py
└── mutations/                        # refusals of BranchRebase, BranchDelete and the merges
backend/infrahub/tasks/merge_watcher.py           # also ends stopped rebases
backend/infrahub/services/                        # heartbeat of a command that holds locks
backend/infrahub/cli/                             # upgrade and trigger_rebase_branches

backend/tests/
├── unit/core/rebase/
├── component/core/rebase/
├── component/core/merge/             # merge after a rebase; removed kind
├── functional/                       # BranchRebase, BranchDelete, the new query
└── integration/schema_lifecycle/     # rebase with steps, rollback, rebase then merge

dev/knowledge/backend/                # schema-changes.md, merge-schema-checks.md,
                                      # branch-status.md, a new schema-change-rebase.md
changelog/                            # one fragment for the rebase, one for each defect fix
```

**Structure Decision**: the rebase gets a package of its own beside `core/merge/`. It holds no
second version of a class that the merge has. The classes that both run stay where they are, and
keep their names in this work; a rename to names that fit both operations is a separate change.

## Delivery order

The work is delivered in the five pull requests of decision 13. PR 3 is divided into two, because it
holds more than 10,000 changed lines. All of them are released together.

- Merged into `develop`: PR 1 ([#12198](https://github.com/opsmill/infrahub/pull/12198)) and PR 2
  ([#12201](https://github.com/opsmill/infrahub/pull/12201)).
- Written and not merged: PR 3.
- Not started: PR 4 and PR 5.

Rules for every pull request:

- It holds at most 10,000 changed lines.
- It holds its own tests, the knowledge documents that it makes out of date, and a changelog
  fragment for each change that a user can notice. No test and no document waits for a last
  pull request.
- Its tests pass. A pull request can leave a behaviour that a later one replaces, because none
  is released alone.

The sizes of PR 1, PR 2, PR 4 and PR 5 below are estimates. The size of PR 3 is counted from its diff.
The estimates assume about 4,000 lines of production
code, and two to three lines of test for each line of production code, which is the proportion of
the pull requests of [IFC-3623](https://opsmill.atlassian.net/browse/IFC-3623) and
[IFC-3714](https://opsmill.atlassian.net/browse/IFC-3714).

### PR 1. Defect fixes (about 1,000 lines)

- FR-015 and FR-016: the read order and the attribute rename.
  - Each fix is one query, in a module that no other pull request edits
    (`core/query/node.py::NodeListGetAttributeQuery`,
    `core/migrations/query/attribute_rename.py::AttributeRenameQuery`).
  - The only condition that the later pull requests add to these two queries is a branch whose
    edges all start at the same time. Today's rebase produces that branch already, so the tests
    run each case twice: on a branch, and on the same branch after today's rebase.
  - Neither fix is written yet, so this is a reading of the code and not the result of a run.
- The diff update after the default branch removed a kind that has relationships, with the tests
  of the rebase and the merge of such a branch.

It depends on no other pull request.

### PR 2. The merge classes prepared for a second operation (about 2,500 lines)

No rebase code. The nine classes that it touches hold 2,613 lines today, and about 25 test files
construct them. Three commits. The first changes no behaviour except the order of the writes of a
refused merge:

1. The collaborators and the values of
   [contracts/internal-interfaces.md](contracts/internal-interfaces.md), each with the merge's
   implementation only:
   - the source and the target of the operation, as one value (`OperationBranches`), on the gate and
     on the step applier;
   - the recorder of the validation of the steps, on the gate;
   - the schema saver and the step migrator, on the step runner;
   - the final check and the completion, on the step applier;
   - the graph reverter and the state restorer, on the rollback handler;
   - the application type and the branch property, on the application repository;
   - the lock namespace, on the state reader of the staged apply;
   - the changes of the branch that count, on the detector of changes to a renamed kind.
2. The rename of `branch` to `target_branch` on an application, in the graph, the model, the
   GraphQL type and the generated files.
3. The time of a reading as a required argument ([research.md](research.md), R15), and the names
   `branch` and `default_branch` for the two branches of a reading.

The tests of the merge, of the pre-merge calculation and of the staged apply pass. Two kinds of
assertion change, and no other:

- the names of the renamed fields: `branch` of an application, and the two branches of a reading
  (`BeforeMergeReading`);
- the order of the writes of a merge that a validation refuses. The gate creates the application
  before it stores the pre-merge result, and today it does so after
  ([contracts/internal-interfaces.md](contracts/internal-interfaces.md), `MergeSchemaGate`). Six
  tests of `backend/tests/unit/core/merge/test_schema_gate.py` assert this order.

### PR 3. A rebase in batches, with a restore (12,934 lines, in two pull requests)

What the two pull requests hold together:

- The rebase lock, the two properties of the branch, the status `NEED_REBASE` from the start,
  and the state reader built with the lock namespace of the rebase.
- The four passes in batches, which replace `RebaseBranchQuery`.
- The orchestrator, for the order of a rebase with no step.
- The rollback handler of the merge with the graph reverter and the state restorer of the
  rebase, for a failure before `branched_from` moves.
- The ender of a stopped rebase and the watcher that calls it, for a rebase with no
  application.
- The refusals of `BranchRebase`, `BranchDelete`, `BranchMerge` and the merge of a proposed change.
- The rebase of an upgrade, with the heartbeat of the upgrade command.
- Knowledge documents: `branch-status.md`, `database-schema.md`, `async-tasks.md` and
  `merge-failure-recovery.md`, in `dev/knowledge/backend/`.

The division:

- **First pull request, 4,179 lines.** The parts that a rebase needs, and that it does not call yet:
  - the heartbeat for a command that holds locks;
  - the changes to the classes of the merge and of the staged apply that a rebase uses;
  - the two properties of the branch, the state store, the four passes, the rollback parts and
    `RebaseGate`, whose refusals no request calls yet;
  - the tests and the benchmarks of these parts.

  The flow still calls `Branch.rebase`, so a user notices no change.
- **Second pull request, 8,755 lines.** The orchestrator, the end of a stopped rebase, the flows, the
  refusals, the rebase of an upgrade, the documents and the changelog fragments. It removes
  `Branch.rebase` and `RebaseBranchQuery`.

A division by behaviour, with the rebase in batches first and the end of a stopped rebase second, would
leave `develop` with stopped rebases that nothing ends.

What a rebase does after this pull request: steps 1 to 4, 6 and 10 to 12 of "What a rebase does,
in order". The schema part is today's: the conflict rule and the combined calculation before the
move, the update of the stored schema changes in the transaction that moves `branched_from`, and
the migrations of the combined calculation afterwards.

Limits that PR 4 removes:

- A failure of those migrations leaves the branch moved, as today.
- A rebase that stopped after `branched_from` moved is finished without the migrations that it had
  not run, and each process keeps the schema that it held for the branch.

Times of the passes at the sizes of run 4, with a heap of 1 GiB, a page cache of 512 MiB and batches of
10,000 edges (2026-12-23, median of 5 runs):

| Edges on the branch | Graph rebase in one transaction | Move in batches | Move, deletion and removal in batches |
| --- | --- | --- | --- |
| 20,000 | 0.20 s | 0.24 s | 0.61 s |
| 200,000 | 2.07 s | 2.71 s | 4.59 s |
| 400,000 | Fails with `MemoryPoolOutOfMemoryError` | 5.58 s | 9.29 s |

The move alone took 29.88 s at 2,000,000 edges.

### PR 4. Ordered schema changes at rebase (about 7,000 lines)

- The gate with the collaborators of the rebase: the conflict rule, the changed peers of a node
  of a renamed kind, the validations and their records.
- The application of a rebase: the repository built for the type `rebase`, the index, the
  deletion of a branch (FR-012), the query `InfrahubSchemaChangeRebaseApplication` and its
  resolver.
- The steps: the saver of schema differences, the final check and the completion, with the step
  runner and the step applier of the merge.
- The rollback of the steps, and the end of a stopped rebase that has an application.
- The rollback of a rebase that fails after `branched_from` moved, in place of the end that PR 3
  gives it. The orchestrator and the ender of a stopped rebase then use the same rollback, which is
  the one of a merge.
- The removal of the combined calculation (FR-011).
- The integration tests of a rebase with steps, of a rebase that rolls back, and of a rebase
  followed by a merge.
- Knowledge documents: `branch-status.md`, `schema-changes.md`, `merge-schema-checks.md` and a new
  `schema-change-rebase.md`, in `dev/knowledge/backend/`.

If this pull request passes 10,000 lines, it is divided in two: the gate and the application
first, then the steps and their rollback.

### PR 5. The upgrade rebase (about 3,000 lines)

FR-010, with its component and integration tests.

### Order

PR 1 depends on none. PR 3 needs PR 2, the second pull request of PR 3 needs its first, PR 4 needs
PR 3, and PR 5 needs PR 4.

The collaborators that PR 2 adds have the merge's implementation only until PR 3 and PR 4 add
the rebase's.

## Risks

- **A change to a class of the merge changes a merge.** Eight classes of the merge change. Each
  change is a new value, or a collaborator that holds code moved out of the class with no change.
  The one change of order is in the gate. The merge tests of each changed class must pass with no
  change to their assertions, except the two kinds that PR 2 names.
- **A collaborator of a merge class has one implementation for a time.** PR 2 adds each
  collaborator with the merge's implementation, and PR 3 and PR 4 add the rebase's. A
  collaborator that the rebase turns out not to need is removed in PR 4.
- **A merge and a pre-merge calculation read their plan at a time.** Today they read the current
  state. Their result changes only when a schema change is applied between their time and the
  read ([research.md](research.md), R15).
- **A rebase with no schema change takes longer than today.** It stores and removes one
  property on each edge of the branch (decision 9). At 200,000 edges the passes take about 2.2 times
  as long as the graph rebase in one transaction (4.59 s and 2.07 s, "PR 3" above).
- **A rebase stops while a part of the branch's edges is moved.** The restore pass selects the
  edges that hold a stored start time, so it restores a branch that is partly moved. Until then a
  read of the branch can choose between a moved edge and an edge that is not moved yet, and
  return the wrong one ([research.md](research.md), R9).
- **A write reaches the branch during a rebase.** An API worker that has not handled the refresh
  accepts a write (decision 3). The limit is recorded in the specification and in
  `dev/knowledge/backend/branch-status.md`.
- **The stored schema of the branch cannot be read between the move and the last step.** The
  steps read it without processing ([research.md](research.md), Point 4). The read option is new;
  its first task is a test on the branches of run 3.
- **The watcher rolls back a rebase that still runs.** The reader of a stopped rebase uses the
  rules of the staged apply: the lock, the active workers and the grace period
  ([research.md](research.md), R8). A lock that is absent while a rebase runs, for example after a
  cache flush, reads as stopped after the grace period. The staged apply has the same limit.
- **The rollback of a stopped rebase keeps failing.** The branch stays `NEED_REBASE` and cannot
  be deleted (decision 7). The failure is logged at each run of the watcher.

## Complexity Tracking

No violation of the constitution needs a justification.

## Decisions of the owner on 2026-12-22

1. The worker writes the first record of a rebase. The request stores nothing, and the status of
   an application gets no `waiting` value.
2. The recurring merge watcher ends a stopped rebase when no user rebases the branch again. There
   is no command `infrahub recover rebase`.
3. The write block of a rebase is the status `NEED_REBASE` and the refresh of the branches, as
   today. A block that every API worker reads at once is out of scope; a separate Jira issue
   covers the locking of a rebase and a merge. The preferred design for that work is a cache key
   that each mutation reads, by extending `core/merge/write_blocker.py::MergeWriteBlocker`.
4. A branch keeps at most one application of a rebase: the latest, whatever its status.
5. One new query, `InfrahubSchemaChangeRebaseApplication(branch: String!)`, returns the latest
   rebase application of a branch.
6. The `Branch` vertex gets the properties `rebase_started_at` and `status_before_rebase`.
7. `BranchDelete` is refused while `rebase_started_at` is set. Recorded without a question,
   because after decision 2 no other option keeps the global branch correct.
8. FR-003: when a conflict is resolved for the branch, the default branch's operation is left out
   of its step.

9. Every rebase moves the edges in batches, whether it has steps or not. The owner said in the
   review of this plan that one path is easier than a choice that depends on the schema changes.
   SC-008 said that a rebase with no schema change takes no longer than today; it now says what
   such a rebase records and that its time is measured.
10. An application holds `source_branch` and `target_branch`, so that a reader can tell whether
    its schema changes cross from one branch to another, and in which direction. The owner
    proposed the two names; [research.md](research.md), R14, states the values for each type.

11. Every reading of a plan takes a time: a merge, a rebase and an apply each read at a stated
    time, so that none includes data that was not validated ([research.md](research.md), R15).
12. The name of a Boolean argument or attribute starts with a verb, so that a call shows that
    the value is a Boolean.

13. The work is delivered in five pull requests of at most 10,000 changed lines, each with its
    own tests and documents: the defect fixes, the changes to the merge classes, the rebase in
    batches, the ordered schema changes at rebase, and the upgrade rebase.

The owner also said, with decision 4, that a merge may need a change so that it does not read the
application of a rebase. The plan of a merge does not read it
([research.md](research.md), R11).

14. The `steps` of a schema change of the default branch do not list the rebases of other
    branches, because a rebase changes the branch of the user and not the default branch.

## Decisions that the sources do not state

The plan made these. Each can be reversed without a change to the rest.

- **A rebase refused for a conflict of the diff records a refused application.** The
  specification said that it records nothing. The gate of the merge records every refusal, and the
  rebase uses that gate, so the specification now says the same. The alternative is a conflict
  check before the gate that records nothing.
- **The rebase fails when the stored schema after the last step differs from the final schema of
  the plan** (step 8). The specification asks for no such check. Without it, a difference would
  be found at the next schema load of the branch.
- **`rebase_started_at` and `status_before_rebase` are cleared in the same transaction as the
  status that ends the rebase**, so the three never disagree.
- **The watcher submits one task for each stopped rebase** and does not end it inside its own
  run, so that its scan of failed merges stays short.
- **A rebase with no step also stores the start time of each edge.** Decision 9 asks for one
  path. A move in batches can stop part way, and a rebase with no step has no application that
  holds the rebase time, so the stored start times are what restores it. The alternative is a
  third property on the branch that holds the rebase time, so that a stopped move continues
  instead; it saves the removal pass and adds a second way to end a stopped rebase.
- **A rebase of a branch holds the default branch in `source_branch`.** The owner
  confirmed this on 2026-12-23. The steps of a rebase and of a merge run in both
  directions, and each step holds its own direction.
- **The edges that the branch closed before the rebase are deleted after the last step
  succeeded**, with the removal of the stored start times. Today they are deleted in the
  transaction of the graph rebase. A deletion cannot be undone, so with batches it moves after
  the point where a rebase can still roll back. The specification said that a rollback does not
  restore these edges; FR-008 and SC-003 now say that it leaves them in place. The alternative
  is to delete them in batches before the move, with the earlier text of the specification.
- **The new index is on `target_branch`** ([research.md](research.md), R14). The read of the
  rebase application of a branch selects by `target_branch`, which has no index today.
- **Name**: the edge `OWNS_SCHEMA_CHANGE`. See [data-model.md](data-model.md).

## Open points of the plan

- Whether the texts of `MergeConstraintsViolatedError` and of the advice constants of
  `core/merge/schema_gate.py` fit a rebase once the advice is a value. The first task of PR 4
  lists every text that the gate can raise.
- Whether PR 4 closes an edge that stays open on a removed attribute. The conflict rule refuses the
  two profile cases of run 2 (an attribute set to read-only, a changed uniqueness constraint) with
  no selection and with the branch selected, as it refuses the removed attribute (run 5). When the
  user sets the value on the branch back to its earlier value, the diff holds no conflict and the
  rebase is accepted. The merge that follows then leaves an open value edge on the removed attribute
  of the default branch. A merge with no rebase before it does the same. The plan assumes that no step
  closes the edge.
- Which migrations write schema vertices, and what they do on the stored schema of a rebased
  branch. `core/migrations/schema/node_kind_update.py` and five queries of
  `core/migrations/query/` name schema vertex labels. PR 4 starts with this check.
- Whether the steps run correctly while the branch still holds the edges that it closed before
  the rebase, whose start time is earlier than the new `branched_from`. A schema load on a branch
  runs the same migrations on a branch that holds closed edges, but their start time is later
  than `branched_from`. PR 4 starts with a test of a branch that changed one value twice.
- Where the end of a stopped rebase reads the `schema_changed_at` of the branch from before the
  rebase, which the rollback handler needs ([research.md](research.md), R7). PR 4 tests whether a
  step changes that value in the database. A new property of the `Branch` vertex is an "ask first"
  item.
- What the upgrade rebase builds for a branch that keeps `NEED_UPGRADE_REBASE` after the end of a
  stopped rebase finished it ([research.md](research.md), R12). The first task of PR 5 records it.
- The key of the separate Jira issue of decision 3 is not known.

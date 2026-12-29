---
description: "Tasks for the five pull requests of ordered schema changes at rebase"
---

# Tasks: Ordered schema changes at rebase

**Input**: Design documents from `dev/specs/ifc-3692-replay-migrations-on-rebase/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/internal-interfaces.md](contracts/internal-interfaces.md),
[quickstart.md](quickstart.md)

**Scope**: This file holds the tasks of the five pull requests of the plan's "Delivery order".

- PR 1 (defect fixes, [#12198](https://github.com/opsmill/infrahub/pull/12198)) and PR 2 (the merge
  classes prepared for a second operation,
  [#12201](https://github.com/opsmill/infrahub/pull/12201)) are merged into `develop`. Their tasks are
  T001 to T059.
- PR 3 (a rebase in batches, with a restore) is T060 to T086. Its code is written and its publication
  (T086) is open. It is divided into two pull requests, because it holds more than 10,000 changed
  lines ([plan.md](plan.md), "PR 3"): [#12239](https://github.com/opsmill/infrahub/pull/12239), then
  [#12223](https://github.com/opsmill/infrahub/pull/12223).
- PR 4 (ordered schema changes at rebase) and PR 5 (the upgrade rebase) are T087 to T153.

**Tests**: Included. The specification has a "Verify" line for FR-015 and FR-016, and the plan
requires each pull request to hold its own tests. In PR 1 each test is written first and fails
before the fix. In PRs 3 to 5 a test that checks a point that the design documents mark as not
verified comes before the code that depends on its result.

**Organization**: Each phase is one pull request, or a part of one.

- PR 1 is a part of User Story 1: FR-015, FR-016 and the removed kind of FR-004.
- PR 2 holds no rebase code and completes no user story. PR 3 needs it, so it is the foundational
  phase for the later pull requests. It comes after PR 1 in this file because PR 1 does not need it.
- PR 3 is the part of User Story 2 that needs no step: the write block, the passes in batches, the
  restore, and the end of a stopped rebase. Its first pull request holds the parts that no flow
  calls yet, and its second pull request holds the flows.
- PR 4 completes User Story 1 and User Story 2. Its first phase holds the checks and the components
  that both stories need.
- PR 5 is User Story 3.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel, because it changes different files and needs no incomplete task
- **[US1]**, **[US2]**, **[US3]**: The task belongs to that user story of [spec.md](spec.md). The
  tasks of PR 2, and the setup, document and publication tasks that serve several stories, have no
  story label.

## Path conventions

- Paths start at the repository root.
- A task names a class, a method or a function, and never a line number.
- Names of new files and classes are proposals and can change in review.

## Differences between the design documents and the code

The code was read for the tasks of PRs 1 and 2 on 2026-12-22, and for the tasks of PRs 3 to 5 on
2026-12-23, at the head of PR 2. The tasks of PRs 4 and 5 were compared with the code of PR 3 on
2026-12-24, at the head of its second pull request
([#12223](https://github.com/opsmill/infrahub/pull/12223)); differences 14 to 21 come from that
comparison. No test was run. The tasks follow the "Task" lines below where the design documents say
something else.

1. An attribute can hold several owners and several sources. The first version of the contract
   copied only one of each when an attribute is renamed. The contract is corrected: only
   `HAS_VALUE` and `IS_PROTECTED` use the latest edge of the type (T007).
2. The order of the writes of a refused merge changes, so six order assertions of
   `backend/tests/unit/core/merge/test_schema_gate.py` change. The first version of the plan said
   that only the renamed field changes in the assertions. The plan is corrected (T021).
3. `AppliedSchemaChanges.highest_version` is the highest version of the branch now, whatever the
   time range of the read.
   - A plan read at a time would then name a version applied after that time.
   - Task: the read also returns the highest version applied at or before the time (T048).
4. For a rebase, `source_branch` of an application is the default branch (owner, 2026-12-23). The
   gate would have stored the branch of the user there, because it uses one value for the reading
   and for the application. The contract is corrected: a new value holds the source and the target
   of the operation, and gives the branch of the user and the default branch (T017, T020, T029).
5. A rebase keeps the owner lists of the branch: it reads them before the graph rebase and writes
   them again on the branch at the rebase time, in the transaction that moves `branched_from`. The
   plan does not name them in its order of a rebase, and the rollback of a rebase with steps never
   gives the rebase time to the graph rollback for the branch.
   - After a rollback, the branch would hold the owner lists written at the rebase time.
   - PR 3 reads them before the first batch of the move and writes them in that transaction
     (`BranchedFromMover`). Task: PR 4 tests what a rollback does with them, and the owner chooses how they are undone
     (T097, T116).
6. `Branch.rebase` ran the graph rebase in one transaction, set `branched_from` and set the
   status `OPEN`. The passes are now in `BranchGraphRebaser` and the status is in the state store,
   so `Branch.rebase` and `Branch.rebase_graph` are removed (T076). The tests that need a rebased
   graph use one helper that runs the passes (T069).
7. Until PR 4, the schema part of a rebase is the combined calculation. It is in one class that
   PR 4 deletes (`CombinedSchemaRebaser`, T072 and T121). When its migrations fail, the rebase runs
   the deletion and the removal, opens the branch, and then raises, so the branch stays moved
   (T075). PR 4 rolls such a rebase back (T118).
8. `MergeScopeResolver.merge_scopes` returns two descriptions of a node set, and each migration
   resolves its description when it runs, which is after the move. The contract says that the
   resolver of the rebase resolves both sets to node IDs before the move.
   - A description resolved after the move can give other nodes, because `branched_from` and the
     stored diff changed.
   - Task: test both descriptions for the five node rows of FR-006, then choose between the
     descriptions built before the move and a scope that holds node IDs (T093, T103).
9. `create_merge_application` stores no `branched_from`. The data model requires it on the
   application of a rebase (T105).
10. The gate starts with the deletion of the unapplied applications of its scope. Decision 4 of the
    plan removes the earlier rebase application whatever its status.
    - Task: the deletion takes the statuses to delete, and the rebase deletes the earlier
      application before the gate runs (T105, T118).
11. The workflow `BRANCH_REBASE` has no concurrency limit. The rebase lock and the state of the
    branch are what refuse a second rebase of a branch (T075, T080).
12. The time parameter of `StagedApplyStateReader.read` is `operation_started_at`, because a rebase
    gives it the start time of a rebase (T066).
13. The move of a rebase changes only an edge that starts before the rebase time. The rebase before
    PR 3 set the start time of every edge that the branch kept. The two differ for an edge that was
    written after the diff update of the rebase, which the write block of PR 3 refuses (T067).
14. The refusal texts of a rebase are functions of `backend/infrahub/core/rebase/refusals.py`, and
    `RebaseGate` raises them. The first version of T088 wrote the texts of a rebase as constants in
    `backend/infrahub/core/rebase/constants.py`. The task is corrected (T088).
15. The end of a stopped rebase that finishes a branch calls
    `RebaseBranchStateStore.open_unless_upgrade_needed`, so that a branch that an upgrade marked
    keeps `NEED_UPGRADE_REBASE` (FR-009). The contract, the data model and the first version of T119
    set `OPEN` for a stopped rebase whose application is `applied`.
    - The branch would be `OPEN` although `migrate_branch` has not run.
    - The contract, the data model, R8 and the task are corrected (T119).
16. `PreMergeState.target_schema_changed_at` is a required value of the rollback handler. The
    orchestrator of a rebase holds the `schema_changed_at` of the branch from before the rebase in
    memory. The end of a stopped rebase runs in another process, and neither the branch nor the
    application stores that value. A merge stores it on the source branch
    (`pre_merge_destination_schema_changed_at`).
    - Task: read whether a step changes `schema_changed_at` of the rebased branch in the database,
      then ask the owner where a rebase stores the earlier value (T119).
17. `MergeRollbackHandler`, `RebaseGraphReverter` and `RebaseStateRestorer` take the branch as a
    constructor value. `build_stopped_rebase_ender` takes no branch, and the flow
    `end_stopped_rebase` builds the ender before it reads the branch (T119).
18. A merge runs the migrations of its steps as submitted flow runs (`MigrationExecutor.WORKFLOW`
    in `backend/infrahub/core/merge/builder.py`). PR 3 runs the migrations of a rebase in the process
    of the rebase (`MigrationExecutor.DIRECT`), so that they stop with the rebase, and because the
    upgrade command has no worker. The first version of T117 did not say which one the steps of a
    rebase use. Task: the step migrator of a rebase keeps `MigrationExecutor.DIRECT` (T117).
19. `_rebase_branch_and_report` in `backend/infrahub/cli/db.py` catches the errors of the rebase of
    one branch, not `trigger_rebase_branches`. The tests of the upgrade command that rebase several
    branches are in `backend/tests/component/core/rebase/test_rebase_during_upgrade.py` (T120).
20. A branch that an upgrade marked keeps `NEED_UPGRADE_REBASE` after the end of a stopped rebase
    finished it (difference 15). Its `branched_from` is then later than the upgrade, and in PR 5 its
    built schema changes can already be stored. The design documents do not say what the next
    upgrade rebase of that branch builds (T138, T140).
21. PR 3 states limits that PR 4 removes, in `dev/knowledge/backend/branch-status.md`, in
    `docs/docs/branches/rebase.mdx` and in the changelog fragment
    `changelog/+rebase-stopped-is-ended.changed.md`. PR 3 also describes the rebase of an upgrade in
    three pages of `docs/docs/deploy-manage/maintain-upgrade/upgrade/`. The first version of T134,
    T135 and T149 did not name them (T134, T135, T149).

---

## Phase 1: Setup

**Purpose**: The rules and the state of the tests before any change

- [X] T001 Read the rules that apply to both pull requests: `dev/guidelines/backend/python.md`, `dev/guidelines/backend/naming.md`, `dev/guidelines/backend/component-design.md`, `dev/guidelines/backend/testing.md`, `dev/guidelines/backend/exceptions.md`, `dev/guidelines/code-doc-style.md`, `dev/knowledge/backend/query-pattern.md`, `dev/knowledge/backend/ownership.md`, `dev/knowledge/backend/schema-change-merge.md` and `dev/knowledge/backend/schema-changes.md`
- [X] T002 Run the existing test files that PR 1 extends, one session at a time, and record any failure that exists before the change: `backend/tests/component/core/test_node_query.py`, `backend/tests/component/core/migrations/schema/test_attribute_name_update.py`, `backend/tests/component/core/migrations/schema/test_owner_field_migrations.py`, `backend/tests/component/core/resource_manager/test_number_pool_attribute_rename.py`, `backend/tests/component/core/diff/test_diff_labels_enricher.py`

---

## Phase 2: User Story 1 - Rebase a branch when both sides changed the schema (Priority: P1), PR 1: defect fixes

**Goal**: A schema owner reads the right value on a branch after they change the kind of an
attribute, or change a value and then rename the attribute. A schema owner whose branch changed a
node of a kind that the default branch removed gets a refusal that names the conflict, and not
`Unable to find the schema '<kind>' in the registry`.

**Independent test**: `backend/tests/component/core/test_branch_value_reads.py` and
`backend/tests/component/core/test_removed_kind_conflict.py` pass, each FR-015 and FR-016 case on
the branch and again on the same branch after today's rebase. No code of PR 2 is needed.

**Size**: about 1,000 changed lines (estimate of the plan), and at most 10,000.

### Shared test data

- [X] T003 [US1] Create `backend/tests/component/core/test_branch_value_reads.py` with its fixtures and helpers:
  - a default branch with a stored schema (`store_default_branch_schema` of `backend/tests/helpers/schema_load.py`) and one kind `TestingWidget` with the attributes `name` (Text, unique) and `color` (Text, optional), loaded with `load_schema_file` of `backend/tests/component/core/schema_change/helpers.py`;
  - a helper that rebases the branch with `infrahub.core.branch.tasks.rebase_branch` and `send_events=False`;
  - a helper that returns an attribute as `NodeManager.get_one` and as a GraphQL query return it;
  - a helper that returns the open edges of one type that a branch holds on an attribute of a node, with status, value and start time.
  - Start from the git-ignored files `backend/tests/component/core/test_local_ifc3692_branch_value_reads.py` and `backend/tests/component/core/test_local_ifc3692_rebase_data_conflict.py`. Copy what is needed, replace printed observations with assertions, create data through the node API, and do not import from these files.

### FR-015: the value of an attribute whose kind the branch changed

- [X] T004 [US1] Add the failing test for FR-015 to `backend/tests/component/core/test_branch_value_reads.py`: create a node with `color` = `red` on the default branch, create a branch, change the kind of `color` from Text to TextArea on the branch. Assert that the branch holds one active and one deleted `HAS_VALUE` edge with the same start time, and that the node manager and the GraphQL query return `red`. Then rebase the branch and assert the same two reads. Run it and confirm that it fails because the reads return no value
- [X] T005 [US1] Add `r.status ASC` as the third key of the two orders of `NodeListGetAttributeQuery.query_init` in `backend/infrahub/core/query/node.py` that lack it: the order in the `CALL (n, a)` block that selects the `HAS_ATTRIBUTE` edge, and the order in the `CALL (a)` block that selects the `HAS_VALUE` edge. The full order is `branch_level DESC, from DESC, status ASC`. Then run T004, `backend/tests/component/core/test_node_query.py` and `backend/tests/component/core/migrations/schema/test_attribute_kind_update.py`

### FR-016: a rename on the branch after a value change on the branch

- [X] T006 [US1] Add the failing tests for FR-016 to `backend/tests/component/core/test_branch_value_reads.py`. In each one, change a property of `color` on the branch, rename `color` to `paint` on the branch, assert, rebase the branch, and assert again:
  - value `red` to `green`: `paint` has exactly one active `HAS_VALUE` edge on the branch, to `green`, and both reads return `green`;
  - protected flag false to true: `paint` has exactly one active `IS_PROTECTED` edge on the branch, to true, and the node manager returns true;
  - two owners and two sources set on the branch in place of an inherited owner and an inherited source: `paint` has both new owners and both new sources, and not the inherited ones;
  - rename after the rebase: change the value on the branch, rebase, then rename, so that every edge of the branch starts at one time when the rename runs. Both reads return `green`;
  - kind change, then rename: change the kind of `color` from Text to TextArea on the branch, rebase, then rename, so that an active and a deleted value edge start at one time. Both reads return `red`.
  - Record which cases fail before T007. The value case must fail. The result of the flag case before the fix is not known.
- [X] T007 [US1] Change `AttributeRenameQuery` in `backend/infrahub/core/migrations/query/attribute_rename.py`:
  - for `HAS_VALUE` and `IS_PROTECTED`, copy to the new attribute only the latest edge of the type across all peers, and only when it is active;
  - for every other edge type (`HAS_ATTRIBUTE`, `HAS_OWNER`, `HAS_SOURCE`, `HAS_OWNER_SOURCE`, `IS_RESERVED`), keep the latest edge for each peer;
  - keep the end of the old attribute as it is: every edge that is the latest for its peer and active is shadowed or closed, also when it is not copied, so that the edges stored on the old attribute do not change;
  - use the order `branch_level DESC, from DESC, status ASC` in the new selection, in the selection for each peer, and in the two orders of `render_selection` (`IS_PART_OF` and `HAS_ATTRIBUTE`), which lack the status today.
- [X] T008 [US1] Run T006 and the tests of every user of the query, one Docker-backed session at a time, and fix any regression in `backend/infrahub/core/migrations/query/attribute_rename.py`: `backend/tests/component/core/migrations/schema/test_attribute_name_update.py`, `backend/tests/component/core/migrations/schema/test_owner_field_migrations.py`, `backend/tests/component/core/resource_manager/test_number_pool_attribute_rename.py`, and the tests of `Migration012RenameTypeAttributeData` (`backend/infrahub/core/migrations/graph/m012_convert_account_generic.py`) in `backend/tests/component/core/migrations/graph/test_012.py`
- [X] T009 [P] [US1] Add a benchmark of an attribute rename on a branch in `backend/tests/benchmark/test_attribute_rename.py`, because no benchmark runs `AttributeRenameQuery`. Follow `dev/guides/backend/writing-benchmarks.md`: a dataset fixture with `scope="module"` whose nodes have a value changed on the branch, one checked run before the measure, `NBR_WARMUP` warm-up runs, then `aio_benchmark`. Alternate between two attribute names so that each run renames every node. Run it with the query from before T007 and after it, and record both times for the pull request description. `NodeListGetAttributeQuery` needs no new benchmark: `backend/tests/benchmark/test_nodemanager_reads.py` runs it

### The diff update after the default branch removed a kind that has relationships

- [X] T010 [P] [US1] Add a failing test to `backend/tests/component/core/diff/test_diff_labels_enricher.py`: enrich a diff that holds a node with a relationship, whose kind the schema of the diff branch does not hold. Cover the diff of the default branch (`diff_branch_name` equal to `base_branch_name`), where the label of the relationship is an empty text, and the diff of a branch whose base branch still holds the kind, where the label comes from the schema of the base branch
- [X] T011 [P] [US1] Create `backend/tests/component/core/test_removed_kind_conflict.py`, starting from the git-ignored file `backend/tests/component/core/merge/test_local_ifc3692_removed_kind.py`. The branch changes `color` of a node from `red` to `green`, and the default branch removes the kind. Run four cases: rebase and merge, each for a kind with a relationship to a peer and for a kind without one. Assert for each:
  - the operation is refused for the conflict on the node. The rebase error contains `contains conflicts with the default branch that must be addressed before rebasing`, and the merge error contains `contains conflicts with the default branch`;
  - the branch is `OPEN`, its `branched_from` did not move, and it still reads `green`.
  - Confirm that the two cases with a relationship fail before T012 with `Unable to find the schema`.
- [X] T012 [US1] Change `DiffLabelsEnricher._update_relationship_labels` in `backend/infrahub/core/diff/enricher/labels.py` so that it reads the schema of the diff branch only when `self.db.schema.has` returns true for the kind, as it does for the base branch. When neither branch holds the kind, the label is an empty text. Then run T010 and T011. If another part of the diff update raises for the same kind, fix it in this pull request and add its case to T011

### Documents and publication of PR 1

- [X] T013 [P] [US1] Add three changelog fragments of the type `fixed` with the `creating-changelog-entries` skill, one for each defect, in `changelog/+attribute-kind-change-value-on-branch.fixed.md`, `changelog/+attribute-rename-after-value-change.fixed.md` and `changelog/+removed-kind-with-relationships-diff.fixed.md`. Each one says what a user reads after the fix and in which condition the defect happened. Compare each statement with the final diff
- [X] T014 [P] [US1] Update the knowledge documents that PR 1 makes incomplete: describe in `dev/knowledge/backend/ownership.md` or `dev/knowledge/backend/database-schema.md`, whichever already describes the rename of an attribute, that a rename copies one value edge and one protected flag edge, and the latest edge for each owner and source. When no document describes it, change none and say so in the pull request description
- [X] T015 [US1] Prepare PR 1:
  - run `uv run invoke format`, `uv run invoke lint` and `uv run invoke docs.validate`;
  - check that the diff has at most 10,000 changed lines and holds no file of `dev/specs/ifc-3692-replay-migrations-on-rebase/` and no `backend/tests/component/core/**/test_local_ifc3692_*.py` file;
  - write the description by `dev/guidelines/pull-requests.md`, and push and open the pull request only when the owner asks for it;
  - after it is open, run the `reviewing-pull-requests` skill on its URL.

**Checkpoint**: PR 1 is complete. A schema owner can use each fix without any later pull request.

---

## Phase 3: Foundational - PR 2: the merge classes prepared for a second operation

**Purpose**: The parts of a merge that a rebase does differently become collaborators or constructor
values, each with the merge's implementation only. PR 3 and PR 4 add the implementations of the
rebase.

**Independent test**: The tests of the merge, of the pre-merge calculation and of the staged apply
pass. Only two kinds of assertion change: the names of the renamed fields (`branch` of an application,
and the two branches of a reading), and the order of the writes of a refused merge (six tests of
T021).

**Size**: about 2,500 changed lines (estimate of the plan), and at most 10,000.

**Commits**: three, in the order below. The tests must pass on the last commit.

**Rules for every task of this phase**:

- Collaborators are required constructor parameters. A `Protocol` stands in the module of the class
  that uses it, as `StepRecordStore` does in `step_runner.py`.
- Code that moves to a collaborator moves without a change to its behaviour, its log events or its
  errors.
- The name of a Boolean argument or attribute starts with a verb.
- No implementation for a rebase, no index on `target_branch`, no read of changed peers, no
  deletion of an application whatever its status, and no `branched_from` on a created application.
  A merge uses none of these. They belong to PR 3 and PR 4.

### Commit 1: collaborators and values

#### The two branches of an operation

- [X] T016 Run the test files of the classes that this commit changes and record any failure that exists before the change: `backend/tests/unit/core/merge/`, `backend/tests/unit/core/schema_change/`, then `backend/tests/component/core/merge/test_rollback_handler.py`, `backend/tests/component/core/merge/test_orchestrator.py`, `backend/tests/component/core/merge/test_orchestrator_step_failure.py` and `backend/tests/component/core/schema_change/test_merge_application_repository.py`
- [X] T017 Create `backend/infrahub/core/merge/operation_branches.py` with the frozen dataclass `OperationBranches`, and its tests in `backend/tests/unit/core/merge/test_operation_branches.py`:
  - it holds `source`, the branch whose changes the operation brings in, and `target`, the branch that the operation writes;
  - it raises `ValueError` unless exactly one of the two has `is_default` true;
  - its properties `user_branch` and `default_branch` return the two branches by role;
  - the tests cover a merge (the branch of the user as `source`), a rebase (the default branch as `source`), a pair of two default branches and a pair with none;
  - `build_branch_merge_orchestrator` in `backend/infrahub/core/merge/builder.py` builds it once and gives it to `build_merge_schema_gate` and `build_merge_schema_step_applier`. When both branches have the same name, it first raises the `ValidationError` that `GraphMerger.merge` raises today (`Unable to merge the branch '<name>' into itself`), so that the user does not get the `ValueError`. `GraphMerger.merge` keeps its own check;
  - update the direct call of `build_merge_schema_gate` in `backend/tests/component/core/diff/test_coordinator_lock.py`;
  - the tests that build a gate or a step applier give their default branch `is_default=True`. `backend/tests/unit/core/merge/test_schema_step_applier.py` does not today.

#### The gate

- [X] T018 In `backend/infrahub/core/merge/schema_gate.py`, give `build_refusal_text` a required argument for the advice that ends a refusal by validations, and give `MergeSchemaGate` a constructor value for it. `build_merge_schema_gate` in `backend/infrahub/core/merge/builder.py` passes `MERGE_REFUSED_BY_VALIDATIONS_ADVICE`. Update the calls in `backend/tests/unit/core/merge/test_schema_gate.py`, and add a test there that a refusal by validations ends with the advice that the gate was given
- [X] T019 Create `backend/infrahub/core/merge/gate_validation_recorder.py` with the merge's implementation of the protocol below, which is declared in `backend/infrahub/core/merge/schema_gate.py`:
  - `GateValidationRecorder.record(*, reading: BeforeMergeReading, validation: BeforeMergeValidation, application: CreatedMergeApplication | None, user_id: str) -> bool`, which records the validation and returns whether its details are stored;
  - the merge's implementation takes `node_id_reader`, `migration_counter`, `record_builder` and `result_store`, holds the body of `MergeSchemaGate._store_result`, and names the branch from the reading;
  - it stores the pre-merge result only when `validation.refuses_merge` is true, and otherwise stores nothing and returns true, because no detail is missing.
- [X] T020 Change `MergeSchemaGate` in `backend/infrahub/core/merge/schema_gate.py` to use the recorder in place of `_store_result` and its four collaborators, and build it in `build_merge_schema_gate` in `backend/infrahub/core/merge/builder.py`:
  - for a refusal by validations: create the application, call the recorder with it, build the refusal text from the returned value, then close the application as `refused` with that text;
  - when the application cannot be created: log `merge.schema_gate.refused_application_not_created`, call the recorder with `application=None`, then raise the refusal;
  - for an accepted plan: create the application when the plan has steps, then call the recorder;
  - when the data validation raises `ImpactValidationError` after a step failed: do not call the recorder, and add `MERGE_DETAILS_NOT_SAVED_ADVICE`, as today;
  - refusals of the plan and of the conflict gate do not call the recorder;
  - `OperationBranches` replaces `source_branch` and `destination_branch`. The reader gets `user_branch` and `default_branch`, the deletion of unapplied applications and the conflict gate get `user_branch`, and the application gets `source` and `target`. Rename the parameter `source_branch` of `DataConflictGate.check` in `backend/infrahub/core/merge/conflict_gate.py`, and of its double in `backend/tests/unit/core/merge/helpers.py`, to `branch`. The log events keep the keys `source_branch` and `destination_branch`;
  - an unexpected error of the recorder now leaves a `running` application. Confirm in `BranchMergeOrchestrator._roll_back` (`backend/infrahub/core/merge/orchestrator.py`) that the rollback closes it.
- [X] T021 Update `backend/tests/unit/core/merge/test_schema_gate.py` for the new order. The writes of a refusal by validations are: create the application, read the node IDs, count the migrations, store the result, close the application. The six tests whose order assertion changes are:
  - `test_check_stores_a_refused_application_and_raises_for_a_validation_that_failed`
  - `test_failure_to_store_the_result_preserves_the_refusal`
  - `test_count_propagates_cancellation_and_unexpected_errors`
  - `test_unexpected_store_error_propagates`
  - `test_data_constraint_refusal_reports_whether_the_validation_was_saved`
  - `test_application_write_failure_preserves_the_constraint_error_and_saved_details`
  - Change no other assertion. Assert in the last one that the result is stored although the application was not created. Add one test that the recorder of an accepted merge with steps receives the created application.
- [X] T022 Add a component test to `backend/tests/component/core/merge/test_orchestrator.py`: when the storage of the pre-merge result raises an error that the gate does not handle, the merge fails, its application is closed as `rolled_back`, and the branch is `OPEN`. When an existing test already covers an error between the creation of the application and the first write of the merge, extend that test instead

#### The step runner

- [X] T023 [P] Create `backend/infrahub/core/schema_change/replay/step_migrator.py` with a class that holds `migration_runner` and the body of `SchemaReplayStepRunner._migrate`, with the same arguments and the same `MigrationError`
- [X] T024 [P] Create `backend/infrahub/core/schema_change/replay/step_schema_saver.py` with the merge's implementation of `StepSchemaSaver`. It takes `candidate_builder`, `executor` and `schema_manager` and holds the body of `SchemaReplayStepRunner._save_and_migrate`. The method is `save_and_migrate(*, step_id: str, step: PlannedStep, target_branch: Branch, at: Timestamp, node_scope: MigrationNodeScope, operation_ats: Sequence[Timestamp], context: InfrahubContext, user_id: str) -> None`
- [X] T025 Change `SchemaReplayStepRunner` in `backend/infrahub/core/schema_change/replay/step_runner.py` to take a schema saver, a step migrator and `step_records`. It keeps the status writes and the present order: it raises the `ValueError` for a step without planned schemas before it stores the step as `running`. Declare the `StepSchemaSaver` protocol there. Wire both classes in `build_schema_replay_step_runner` in `backend/infrahub/core/schema_change/factory.py` (needs T023 and T024)
- [X] T026 Update the construction of the runner, with no change to an assertion, in `backend/tests/unit/core/schema_change/replay/test_step_runner.py`, `backend/tests/unit/core/merge/test_schema_step_applier.py`, `backend/tests/component/core/merge/helpers.py` and `backend/tests/component/core/merge/test_merge_holds_the_graph_lock.py`. Run the two unit test files

#### The step applier

- [X] T027 [P] Create `backend/infrahub/core/merge/steps_final_check.py` with the merge's implementation of `StepsFinalCheck.check(*, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp]) -> None`. It takes `validation_runner`, `records`, `schema_manager` and the target branch, and holds the body of `MergeSchemaStepApplier._run_final_check`. It reads the schema after the last step from the registry, and the schema at `branched_from` from `gate_result.plan.ancestor_schema`. It raises `MergeSchemaStepFailedError` and `MergeFinalCheckFailedError` as today
- [X] T028 [P] Create `backend/infrahub/core/merge/steps_completion.py` with the merge's implementation of `StepsCompletion.complete(*, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp], user_id: str) -> None`. It takes `records`, `version_resolver`, `lock_registry` and the target branch, and holds the body of `MergeSchemaStepApplier._complete`
- [X] T029 Change `MergeSchemaStepApplier` in `backend/infrahub/core/merge/schema_step_applier.py`, and its wiring in `build_merge_schema_step_applier` in `backend/infrahub/core/merge/builder.py` (needs T027 and T028):
  - `OperationBranches` replaces `source_branch` and `destination_branch`. The steps write to `target`, and `scope_resolver.merge_scopes` gets `user_branch` as `branch` and `default_branch`;
  - the final check and the completion are collaborators. Declare the two protocols there;
  - `records` stays for `get_failed_migration`. `validation_runner`, `version_resolver` and `lock_registry` leave the applier;
  - the check that a plan with steps has an `ancestor_schema` stays in `apply`, before the first step;
  - `apply` reads the registry schema that it compares for its return value after the final check.
- [X] T030 Update the construction of the applier, with no change to an assertion, in `backend/tests/unit/core/merge/test_schema_step_applier.py`, `backend/tests/component/core/merge/helpers.py` (`FixedMergeSchemaStepApplier`, `step_applier_with`, `FailingValidationRunner` and the failures at the final check and at the copies) and `backend/tests/component/core/merge/test_merge_holds_the_graph_lock.py`. Run the unit test file and `backend/tests/component/core/merge/test_orchestrator_step_failure.py`

#### The rollback handler

- [X] T031 In `backend/infrahub/core/diff/merger/merger.py`, rename the property `DiffMerger.merge_started` to `has_started`, and the method `rollback(merge_started_at, step_timestamps)` to `revert(*, started_at, step_timestamps)`, so that the class satisfies `GraphReverter`. Do not rename `Branch.merge_started_at`. Update the callers in the tests:
  - `backend/tests/component/core/diff/test_merge_failure_rollback.py`
  - `backend/tests/component/core/migrations/schema/test_all_migrations_rollback.py`
  - in `backend/tests/component/core/diff/merge/`: `test_target_branch_migration.py`, `test_delete_edge_cases.py`, `test_sequential_rel_property_updates.py`, `test_manual_conflict_resolution.py`, `test_relationship_set_to_null.py`, `test_conflict_resolved_source.py`, `test_conflict_resolved_base.py`, `test_ownership_merge.py` and `test_clean_merge.py`
- [X] T032 [P] Create `backend/infrahub/core/merge/state_restorer.py` with the merge's implementation of `OperationStateRestorer.restore(*, pre_state: PreMergeState, user_id: str) -> None`. It takes the database, the source branch, `merge_write_blocker` and the logger. It holds the end of `MergeRollbackHandler.rollback`: it restores `branched_from` and `OPEN`, saves the branch and refreshes its cached copy, then lifts the write protection. A failure to save the branch is raised. A failure to lift the write protection is logged and not raised
- [X] T033 Change `MergeRollbackHandler` in `backend/infrahub/core/merge/rollback_handler.py`, and its wiring in `build_branch_merge_orchestrator` in `backend/infrahub/core/merge/builder.py` (needs T031 and T032):
  - `diff_merger` becomes a `GraphReverter` with `has_started: bool` and `revert(*, started_at: Timestamp, step_timestamps: Sequence[Timestamp]) -> None`. Declare the protocol there;
  - the restorer replaces `source_branch`, `merge_write_blocker` and `db`. The handler logs a failure of the restorer with today's message and returns false;
  - `destination_branch` becomes `target_branch`;
  - `PreMergeState.destination_schema_changed_at` becomes `target_schema_changed_at`. Update both places in `BranchMergeOrchestrator._capture_pre_merge_state` in `backend/infrahub/core/merge/orchestrator.py`;
  - the handler still raises nothing but a cancellation, still runs the revert, the realignment and the close under the global schema lock, and still realigns the schema only when `has_started` is true.
- [X] T034 Update the construction of the handler and of `PreMergeState`, with no change to an assertion, in `backend/tests/component/core/merge/test_rollback_handler.py`, `backend/tests/component/core/merge/test_orchestrator.py`, `backend/tests/component/core/merge/helpers.py` (`RollbackHandlerOfAStoppedWorker`) and `backend/tests/component/core/diff/test_merge_failure_rollback.py`, and in any other test file that a search for `PreMergeState(` or `merge_started=` finds. Run the four files, and the files of T031, one Docker-backed session at a time

#### The application repository, the state reader and the detector

- [X] T035 In `backend/infrahub/core/schema_change/merge_application_repository.py`, add a frozen dataclass for the application scope, which holds the application type (`SchemaChangeApplicationType`) and the property that names the branch of the user. Restrict the property to a closed set of names, because it is written into the Cypher text. `MergeApplicationRepository` takes the scope as a required constructor value and uses it in:
  - `create_merge_application`, for the application type. It keeps its two branch parameters and stores what it is given;
  - `MergeApplicationQuery`, for the type and the property, in place of the fixed `merge_type` and `source_branch`;
  - `MergeApplicationDeleteUnappliedQuery`, for the property, and for a new filter on the application type in each of its four `MATCH` clauses.
  - `build_merge_application_repository` in `backend/infrahub/core/schema_change/factory.py` passes the scope of a merge, so the calls of the factory do not change.
  - The parameter `source_branch` of `delete_unapplied_merge_applications`, `get_merge_application`, `get_latest_merge_application` and `get_latest_merge_summary` becomes `branch`, the branch of the user, because the scope names the property that it is compared with. Update `MergeApplicationStore` in `backend/infrahub/core/schema_change/protocols.py`, the doubles in `backend/tests/helpers/merge_application_doubles.py`, and each call that a search for these four names in `backend/` finds. The method names stay.
- [X] T036 Run `backend/tests/unit/core/schema_change/test_merge_application_repository.py` and `backend/tests/component/core/schema_change/test_merge_application_repository.py` with no change to an assertion. Update only the direct construction of the repository in `RepositoryFailingAtTheCopies` and `fail_at_the_write_of_the_copies` in `backend/tests/component/core/merge/helpers.py`
- [X] T037 Give `StagedApplyStateReader` in `backend/infrahub/core/schema_change/staging/apply_state.py` the lock namespace as a required constructor value. `build_staged_apply_state_reader` in `backend/infrahub/core/schema_change/factory.py` passes `SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE`. Update the constructions in `backend/tests/unit/core/schema_change/staging/test_apply_state.py`, `test_discarder.py` and `test_staged_applier.py` of the same directory. Add a test to `test_apply_state.py` that a reader built with another namespace reads the lock of that namespace and not the lock of a staged apply
- [X] T038 Give `RenamedKindNodeChangeDetector` in `backend/infrahub/core/schema_change/replay/renamed_kind_node_detector.py` a required constructor value: the set of change types of the branch that count for a kind that the default branch renamed. In PR 2 the type of the set has one member, the added attribute, because no read exists for another one. `RenamedKindNodeRefusal` builds the words `added an attribute to` from the set and gives the same text as today. `build_renamed_kind_node_change_detector` in `backend/infrahub/core/schema_change/factory.py` passes the set of a merge. Update the construction in `backend/tests/unit/core/schema_change/replay/test_renamed_kind_node_detector.py` with no change to an assertion
- [X] T039 Run the unit tests of this commit together: `uv run pytest backend/tests/unit/core/merge backend/tests/unit/core/schema_change`. Then commit the work as the first commit of PR 2 when the owner asks for a commit

### Commit 2: `branch` of an application becomes `target_branch`

Values that [data-model.md](data-model.md) and [research.md](research.md) R14 set: for a load and an
apply, `target_branch` is the branch of the load or the apply and `source_branch` is null; for a
merge, `source_branch` is the merged branch and `target_branch` is the default branch.
`SchemaChange.branch` and `SchemaChangeImpact.branch` keep their name. No graph migration is
written, because the property is not in a release.

- [X] T040 Rename the field `SchemaChangeApplication.branch` to `target_branch` in `backend/infrahub/core/schema_change/models.py`, and the stored property in `application_to_properties` and `application_from_properties` in `backend/infrahub/core/schema_change/record_serializer.py`. Update each place that creates an application: `create_schema_change` and the start of a staged apply in `backend/infrahub/core/schema_change/repository.py`, and `create_merge_application` in `backend/infrahub/core/schema_change/merge_application_repository.py`. Rename the parameter `branch` of `create_merge_application` to `target_branch` in `backend/infrahub/core/schema_change/protocols.py`, in the double in `backend/tests/helpers/merge_application_doubles.py`, in `MergeSchemaGate._create_application` in `backend/infrahub/core/merge/schema_gate.py`, and in each call in the tests
- [X] T041 Rename the property in the Cypher that selects an application by it: the two matches of `SchemaChangeDeleteByBranchQuery` in `backend/infrahub/core/schema_change/queries/branch_deletion.py`, and the match of the loads in `SchemaChangeDeleteLoadsOfBranchQuery` in `backend/infrahub/core/schema_change/queries/rebase.py`. Then search `backend/infrahub/core/schema_change/` for each use of the application label, including `history_reader.py`, `impact_repository.py` and `queries/`, and confirm that none reads `branch` of an application
- [X] T042 Rename the GraphQL field `InfrahubSchemaChangeApplication.branch` to `target_branch` in `backend/infrahub/graphql/types/schema_change.py`, with a description that says it is the branch that the schema changes were applied to and, for a merge, the default branch. Update `build_schema_change_application_node` and the comparison with `parent.application.branch` in `backend/infrahub/graphql/resolvers/schema_change.py`
- [X] T043 Regenerate and keep the generated files: `uv run invoke schema.generate-graphqlschema` for `schema/schema.graphql`, then `cd frontend/app && pnpm codegen && pnpm codegen:graphql` for `frontend/app/src/shared/api/graphql/generated/`. Edit none by hand
- [X] T044 Update the name of the field in the tests, with no other change to an assertion:
  - unit: `backend/tests/unit/core/schema_change/test_record_serializer.py`, `backend/tests/unit/core/schema_change/helpers.py`, `backend/tests/unit/core/merge/test_application_closer.py`, `backend/tests/unit/core/merge/test_orchestrator.py`, `backend/tests/unit/core/merge/helpers.py`, `backend/tests/unit/graphql/resolvers/test_schema_change.py`
  - helpers: `backend/tests/helpers/schema_change.py`, `backend/tests/helpers/schema_load.py`, `backend/tests/component/core/schema_change/helpers.py`
  - component: `test_repository.py`, `test_history_reader.py`, `test_delete_by_branch.py` and `test_merge_application_repository.py` in `backend/tests/component/core/schema_change/`, `backend/tests/component/core/merge/test_failure_detection.py`, `backend/tests/component/core/merge/test_orchestrator.py`, `backend/tests/component/graphql/queries/test_schema_change.py`, `backend/tests/component/graphql/queries/test_schema_change_before_merge_result.py`
  - functional and integration: each query in `backend/tests/functional/schema_change/`, `backend/tests/integration/` and `backend/tests/integration_docker/` that selects `branch` of an application
  - Change only what is about an application. Many of these files also name the `branch` of a schema change or of an impact.
- [X] T045 Add a test of the scope to `backend/tests/component/core/schema_change/test_merge_application_repository.py`. Build a second repository with the type `SchemaChangeApplicationType.REBASE` and the property `target_branch`. On one branch, store a load, a refused merge of the branch, and a refused application that the second repository creates with the default branch as `source_branch` and the branch as `target_branch`. Assert that each repository reads only its own application, and that the deletion of the unapplied applications by each repository deletes only its own and keeps the load
- [X] T046 Run the unit test files of T044, then its component test files and `backend/tests/component/core/schema_change/test_merge_application_repository.py`, one Docker-backed session at a time. Then commit the work as the second commit of PR 2 when the owner asks for a commit

### Commit 3: the time of a reading is a required argument

- [X] T047 Add failing tests of a reading at a time to `backend/tests/component/core/merge/test_schema_plan_builder.py`. Load a schema change on the default branch and one on the branch, take a time, load one more schema change on each side, then build the plan at that time. Assert:
  - the plan has one step for each schema change applied at or before the time and none for the later ones;
  - `branch_version` and `default_branch_version` are the highest versions at the time;
  - `schema_hash` and `default_branch_schema_hash` equal the hashes of the two schemas at the time;
  - for a default branch whose only schema change after `branched_from` is later than the time, the plan has no step for it and names the version from before `branched_from`;
  - a plan built at a time after every schema change equals the plan of today.
- [X] T048 Make the read of the applied schema changes return what a reading at a time needs. In `SchemaChangeAppliedListQuery` (`backend/infrahub/core/schema_change/queries/applied.py`) and `AppliedSchemaChanges` (`backend/infrahub/core/schema_change/repository.py`), add the highest version of the branch applied at or before `applied_at_or_before`, or the highest version when the range has no such bound. `highest_version` keeps its meaning. Both values come from the one query, because `test_plan_reads_the_schema_changes_of_both_sides_in_one_query` asserts one query. Update the fake readers in `backend/tests/unit/core/schema_change/helpers.py` and `backend/tests/unit/core/merge/helpers.py`, and add a case to the tests of `list_applied_schema_changes` in `backend/tests/component/core/schema_change/test_repository.py`
- [X] T049 Make `at: Timestamp` a required argument of `MergeSchemaPlanBuilder.build` in `backend/infrahub/core/merge/schema_plan_builder.py` and of `MergeSchemaPlanSource.build` in `backend/infrahub/core/schema_change/protocols.py` (needs T048):
  - rename its parameters `source_branch` and `destination_branch` to `branch` and `default_branch` in both, because the plan is the same for a merge and a rebase;
  - `_read_applied_schema_changes` gives `applied_at_or_before=at` to both ranges;
  - for each branch, when `highest_version` equals the highest version at the time, no schema change was applied after the time, and the builder reads `current_schemas.read_schema` as today. Otherwise it reads `schema_reader.load_schema(branch=..., at=at)`;
  - `branch_version` and `default_branch_version` are the highest versions at the time.
- [X] T050 Make `at: Timestamp` a required argument of `BeforeMergeReader.read` in `backend/infrahub/core/schema_change/before_merge/reader.py` and of `BeforeMergeReadingSource.read` in `backend/infrahub/core/schema_change/before_merge/protocols.py`. Rename the parameters `source_branch` and `destination_branch` of both, and the fields of the same names of `BeforeMergeReading` in `backend/infrahub/core/schema_change/before_merge/models.py`, to `branch` and `default_branch`, and update `record_builder.py`, `migration_counter.py`, `step_validator.py` and `runner.py` in the same directory. The reader gives the time to the plan builder, stores it as `calculated_at` and gives it to `merge_scopes`. Remove the `clock` of the reader, and its argument in `build_before_merge_reader` in `backend/infrahub/core/schema_change/factory.py`. `MergeSchemaGate.check` in `backend/infrahub/core/merge/schema_gate.py` passes `at=merge_at`. `backend/infrahub/core/schema_change/before_merge/runner.py` already passes the end time of its diff (needs T049)
- [X] T051 Update the callers and the fakes in the tests, with no change to an assertion except the names of the two branches of a reading: `backend/tests/unit/core/merge/test_schema_plan_builder.py`, `backend/tests/unit/core/merge/helpers.py` (`FixedMergeSchemaPlanSource`, `FixedBeforeMergeReader`), `backend/tests/unit/core/schema_change/before_merge/test_reader.py`, `backend/tests/component/core/merge/test_schema_plan_builder.py`, `backend/tests/component/core/merge/test_merge_holds_the_graph_lock.py` (`RecordingPlanReader`), `backend/tests/component/core/merge/helpers.py`, and `test_runner.py` and `test_migration_counter.py` in `backend/tests/unit/core/schema_change/before_merge/`. In `backend/tests/unit/core/merge/test_schema_gate.py`, assert that the gate reads at the merge time. In `test_reader.py`, assert that the plan builder and the scope resolver receive the time of the reading
- [X] T052 Run T047, the files of T051, `backend/tests/unit/core/schema_change/before_merge/test_runner.py`, `backend/tests/component/core/schema_change/before_merge/test_tasks.py` and `backend/tests/component/core/schema_change/before_merge/test_out_of_date_reader.py`, one Docker-backed session at a time. Then commit the work as the third commit of PR 2 when the owner asks for a commit

**Checkpoint**: The classes of the merge take a second implementation of each part that a rebase does
differently. A merge does what it did before, except for the two changes that the contract states:
the order of the writes of a refused merge, and the time of a reading.

---

## Phase 4: Documents and publication of PR 2

- [X] T053 [P] Update `dev/knowledge/backend/schema-change-merge.md`: the order in which the gate creates the application, stores the pre-merge result and closes the application ("The checks before the first write" and "The before-merge result"), the classes that save and migrate a step ("The steps"), the classes of "The final check" and "The copies", the graph reverter and the state restorer ("When a merge fails"), and the time at which the plan is read. In the same pass, delete the repeated line `still close it.` in "The checks before the first write"
- [X] T054 [P] Update `dev/knowledge/backend/schema-changes.md`: `target_branch` of an application in the list of records, in "Why the edges have no `branch` property" and in "Deleting a branch"; and the filter on the application type in the deletion that the checks of a merge run
- [X] T055 [P] Search `dev/knowledge/backend/` for `merge_started`, `diff_merger.rollback`, `destination_schema_changed_at`, `StagedApplyStateReader`, `_store_result`, `_run_final_check` and `_save_and_migrate`, and correct each statement that PR 2 made wrong. Leave the two documents of T053 and T054 to those tasks. Check at least `merge-failure-recovery.md`, `schema-change-apply.md` and `merge-schema-checks.md`
- [X] T056 [P] Search `docs/docs/branches/merge.mdx`, `docs/docs/proposed-changes/overview.mdx`, `docs/docs/schema/stage-a-schema-change.mdx` and `changelog/` for a query or a text that names `branch` of an application, and correct it. PR 2 gets no changelog fragment of its own when none is found, because the renamed field is not in a release and no other change is one that a user can notice
- [X] T057 Confirm the benchmark coverage of the queries that PR 2 changes (`MergeApplicationQuery`, `MergeApplicationDeleteUnappliedQuery`, `SchemaChangeAppliedListQuery`) in `backend/tests/benchmark/intensive/test_merge_schema_changes.py`, which merges branches with schema changes. Extend it only when it does not reach one of them. State the result in the pull request description, and name the label `ci/run-intensive-benchmarks`, which that directory needs in CI
- [X] T058 Run the tests that use the whole merge, one session at a time: `backend/tests/component/proposed_change/test_merge_refused_by_schema_changes.py`, `backend/tests/component/core/merge/test_recovery_rollback.py`, `backend/tests/component/core/merge/test_merge_of_changes_to_nodes_of_a_renamed_kind.py`, `backend/tests/functional/merge/test_merge_rename_refusals.py` and `backend/tests/functional/schema_change/test_rebase_then_merge_schema_changes.py`. Do not run the whole component suite, which CI runs
- [X] T059 Prepare PR 2:
  - run `uv run invoke format`, `uv run invoke lint` and `uv run invoke docs.validate`;
  - check that the diff has at most 10,000 changed lines and holds no file of `dev/specs/ifc-3692-replay-migrations-on-rebase/` and no `test_local_ifc3692_*.py` file;
  - list in the description each assertion that changed and why, and the two changes of behaviour of the checkpoint of Phase 3;
  - write the description by `dev/guidelines/pull-requests.md`, and push and open the pull request only when the owner asks for it;
  - after it is open, run the `reviewing-pull-requests` skill on its URL.

---

## Phase 5: Setup of PRs 3 to 5

**Purpose**: The rules, the branch and the state of the tests before PR 3

- [X] T060 Read the rules that PRs 3 to 5 add to those of T001: `dev/knowledge/backend/branch-status.md`, `dev/knowledge/backend/database-schema.md`, `dev/knowledge/backend/database-indexes.md`, `dev/knowledge/backend/write-lock-order.md`, `dev/knowledge/backend/cypher-runtimes.md`, `dev/knowledge/backend/merge-failure-recovery.md`, `dev/knowledge/backend/diff-conflicts.md`, `dev/knowledge/backend/async-tasks.md`, `dev/knowledge/backend/testing.md`, `dev/guidelines/backend/prefect-payloads.md`, `dev/guidelines/backend/calls-per-item.md`, `dev/guidelines/constants.md`, `dev/guides/backend/creating-async-tasks.md`, `dev/guides/backend/writing-benchmarks.md` and the `neo4j-cypher-guide` skill
- [X] T061 Create the branch of PR 3 from `ajtmccarty/ifc-3692-rebase` (PR 2), or from `develop` when PR 2 is merged there. Then run the existing test files that PR 3 changes, one Docker-backed session at a time, and record any failure that exists before the change: `backend/tests/component/core/test_branch_rebase.py`, `backend/tests/component/core/test_rebase_schema_change_records.py`, `backend/tests/component/core/test_relationships_rebase.py`, `backend/tests/component/core/agnostic_retirement/test_on_rebase.py`, `backend/tests/component/core/diff/merge/test_ownership_rebase.py`, `backend/tests/component/graphql/mutations/test_branch.py`, `backend/tests/unit/core/schema_change/staging/test_apply_state.py` and `backend/tests/functional/branch/test_branch_needs_rebase.py`

---

## Phase 6: User Story 2 - A rebase that fails leaves the branch as it was (Priority: P2), PR 3: a rebase in batches, with a restore

**Goal**: A schema owner rebases a branch of any size, because no pass over the edges of the branch
has a limit from the memory of one transaction. A rebase that fails before `branched_from` moves
leaves the branch as it was. While a rebase of a branch runs, a second rebase and a deletion of the
branch are refused, and a data write and a schema load are refused as for any `NEED_REBASE` branch.
A rebase that stopped is ended by the next rebase of the branch or by the merge watcher.

**Independent test**: `backend/tests/component/core/rebase/` and
`backend/tests/unit/core/rebase/` pass, with scenario 2, scenario 8 and the three points of
scenario 7 that have no application ([quickstart.md](quickstart.md)). The existing rebase tests of
T061 give the same schema and data as before.

**Size**: 12,934 changed lines, in two pull requests of 4,179 and 8,755 changed lines. About 7,700
of the added lines are tests.

- **First pull request** (T062 to T071): the state of a rebase on the branch, the four passes in
  batches with their benchmarks, the rollback parts, `RebaseGate`, the heartbeat for a command that
  holds locks, and the changes to the classes of the merge and of the staged apply that a rebase uses.
  The rebase does not call the passes yet, so a user notices no change.
- **Second pull request** (T072 to T085): the orchestrator, the end of a stopped rebase, the flows,
  the refusals, the rebase of an upgrade, the documents and the changelog fragments. It removes
  `Branch.rebase` and `RebaseBranchQuery`.

**What a rebase does after this pull request** ([plan.md](plan.md), "PR 3"): steps 1 to 4, 6 and 10
to 12 of "What a rebase does, in order". The schema part is today's: the conflict rule and the
combined calculation before the move, the update of the stored schema changes in the transaction
that moves `branched_from`, and the migrations of the combined calculation afterwards.

**Rules for every task of this phase**:

- Each class of `backend/infrahub/core/rebase/` takes its collaborators as required constructor
  parameters. `backend/infrahub/core/rebase/factory.py` builds every component before the work
  starts, and reads the settings and the lock registry there.
- Each query is a `Query` class that builds its text in `__init__` and returns a typed result. An
  edge type is written into the text from the closed enum `DatabaseEdgeType`. Every other value is
  a parameter.
- Each pass over the edges of a branch runs in batches of `REBASE_EDGE_BATCH_SIZE` edges, each
  batch in its own transaction, and selects what is left to do, so that a pass that stopped can run
  again.
- A test uses no mock. A test double implements a protocol. A test that rebases or restores a
  branch calls `verify_graph` afterwards.
- No application of the type `rebase`, no gate of the merge and no step. They belong to PR 4.

### Measurement and constants

- [X] T062 [US2] Measure before the queries are written, in the git-ignored file `backend/tests/component/core/test_local_ifc3692_rebase_temporary_property_timing.py`, which stays local:
  - write the move of [research.md](research.md), Point 8, in two forms: one statement with `CALL (...) { ... } IN TRANSACTIONS OF $batch_size ROWS` in an auto-commit transaction, as `MergeApplicationDeleteUnappliedQuery` has it, and one statement with `LIMIT $batch_size` that the caller runs until it changes no edge, as `DeleteBranchEdgesQuery` has it;
  - run both at 20,000, 200,000 and 400,000 edges on the branch, with `RebaseBranchQuery` beside them at the first two sizes, in the test container of run 4 (heap of 1 GiB, page cache of 512 MiB);
  - record each time for the pull request description, and use in T067 the form that completes at 400,000 edges. When both complete, use the faster one.
- [X] T063 [P] [US2] Create the package `backend/infrahub/core/rebase/` (read `dev/knowledge/backend/package-init-files.md` for the `__init__.py`) with `backend/infrahub/core/rebase/constants.py`, which holds, each with a docstring, `BRANCH_REBASE_LOCK_NAMESPACE = "branch-rebase"`, `REBASE_EDGE_BATCH_SIZE = 10_000`, `RETIREMENT_BATCH_SIZE` and `UPGRADE_REBASE_GRACE_PERIOD_SECONDS`. `REBASE_PREVIOUS_FROM_PROPERTY = "rebase_previous_from"` is in `backend/infrahub/core/query/branch.py`, beside the queries that write it. Name the lock namespace and the edge property in the summary of the pull request

### The state of the branch and the lock

- [X] T064 [US2] Add two fields to `Branch` in `backend/infrahub/core/branch/models.py`, and a component test in `backend/tests/component/core/test_branch.py`:
  - `rebase_started_at: str | None = None`: "the time at which a worker started a rebase of the branch. Null when no rebase runs or stopped." A validator stores it as a timestamp text, as `set_merge_started_at` does;
  - `status_before_rebase: BranchStatus | None = None`: "the status of the branch before that rebase: `OPEN`, `NEED_REBASE` or `NEED_UPGRADE_REBASE`. Null when `rebase_started_at` is null.";
  - the test saves a branch, removes both properties from its vertex, loads it and asserts that both fields are null. This confirms that the two properties need no graph migration ([plan.md](plan.md), "Storage");
  - run `uv run invoke schema.generate-graphqlschema` and confirm that `schema/schema.graphql` does not change, because `BranchType` in `backend/infrahub/graphql/types/branch.py` does not expose the two fields.
- [X] T065 [US2] Create `RebaseBranchStateStore` in `backend/infrahub/core/rebase/state_store.py`, with component tests in `backend/tests/component/core/rebase/test_state_store.py`. Each write is one statement that reads the stored branch, sets only the properties of the rebase, the status and the schema hash, and replaces the cached copy of the branch, unless that copy has another schema hash. [contracts/internal-interfaces.md](contracts/internal-interfaces.md) lists every method:
  - `start(*, branch: Branch, at: Timestamp) -> None` stores the status in `status_before_rebase`, then sets `NEED_REBASE` and `rebase_started_at`. It raises `ValueError` when `rebase_started_at` is already set, and `ValidationError` when the stored status is not `OPEN`, `NEED_REBASE` or `NEED_UPGRADE_REBASE`, or when the start time is not later than the stored `branched_from`. The start, the restore and the end run again after a transient error of the database;
  - `restore(*, branch: Branch, user_id: str) -> None` sets the status from `status_before_rebase` and clears both properties;
  - `open(*, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None` sets `OPEN` and the hash, and clears both properties;
  - `list_started() -> list[BranchGetRebaseStartedQueryResult]` returns the name and the start time of each branch whose `rebase_started_at` is set, without the branches whose status is `DELETING`;
  - `Branch.update` never writes the two properties, and does not write the status while the database holds a start time, because the branch object can have been read before the rebase started;
  - the tests cover each of the three statuses before a rebase, and assert after each write what the database and the registry hold.
- [X] T066 [US2] Create `RebaseGate` in `backend/infrahub/core/rebase/gate.py`, which reads the state of a rebase and holds each refusal, and `build_rebase_gate(*, cache: InfrahubCache, worker_liveness: WorkerLiveness) -> RebaseGate` in a new `backend/infrahub/core/rebase/factory.py`. The factory gives it a `StagedApplyStateReader` with `BRANCH_REBASE_LOCK_NAMESPACE` and `config.SETTINGS.main.merge_failure_grace_period_seconds`. Rename the parameter `running_apply_started_at` of `StagedApplyStateReader.read` (`backend/infrahub/core/schema_change/staging/apply_state.py`) and of its protocol in `backend/infrahub/core/schema_change/protocols.py` to `operation_started_at`, with its two callers, because a rebase gives the start time of a rebase. Add unit tests in `backend/tests/unit/core/rebase/test_gate.py` and `test_factory.py`, on the start time of a branch ([quickstart.md](quickstart.md), scenario 7):
  - `rebase_started_at` is null: `NONE`;
  - an active worker holds the rebase lock: `RUNNING`;
  - a worker that is not active holds it: `RUNNING` before the grace period ends, and `STOPPED` after it;
  - the lock is absent after the grace period: `STOPPED_WITHOUT_LOCK`;
  - a lock of the staged apply of the same branch does not count.

### The four passes over the edges of a branch

- [X] T067 [US2] Add the four query classes of [contracts/internal-interfaces.md](contracts/internal-interfaces.md), "`BranchGraphRebaser` and its queries", to `backend/infrahub/core/query/branch.py`, in the form that T062 chose. Each starts from the index on the `branch` property of each edge type, as `RebaseBranchQuery` does, and returns how many edges it changed:
  - `RebaseMoveEdgesQuery`: for each edge of the branch that is open at the rebase time, starts before it and holds no stored start time, store `from` in `rebase_previous_from` and set `from` to the rebase time. An edge is open at the rebase time when it has no `to`, or a `to` at or after the rebase time. Today's query also moves an edge that starts after the rebase time; the contract does not, so state this difference in the pull request description;
  - `RebaseStartTimesRestoreQuery`: for each edge of the branch that holds the property, set `from` back and remove the property;
  - `RebaseClosedEdgesDeleteQuery`: delete each edge of the branch whose `to` is before the rebase time, and each vertex that this leaves with no edge, except the `NoOwner` vertex. Follow `DeleteBranchEdgesQuery` for the deletion of a vertex in the batch that removes its last edge;
  - `RebaseStartTimesRemoveQuery`: remove the property from each edge of the branch that holds it;
  - add to `backend/tests/component/core/test_branch_rebase.py` a test that each of the four queries reads the edges of the branch from the index of each edge type, with `backend/tests/helpers/query_plan.py`, as `test_rebase_query_reads_the_edges_of_the_branch_by_type` asserts it for today's query.
- [X] T068 [US2] Create `BranchGraphRebaser` in `backend/infrahub/core/rebase/graph_rebaser.py`, with one method for each pass (`move`, `restore`, `delete_closed_edges`, `remove_start_times`), each of which runs its query in batches until nothing is left. Add component tests in `backend/tests/component/core/rebase/test_graph_rebaser.py`, with data created through the node API: a node created on the branch, a node of the default branch whose value the branch changed twice, a node that the branch deleted, and a relationship that the branch changed. Use a batch size of 2 in the tests, as a constructor value, so that each pass needs several batches. Assert:
  - after the move: each open edge of the branch starts at the rebase time and holds its earlier start time, and each edge that the branch closed before the rebase time is unchanged;
  - after the move and the restore: each edge of the branch equals the edge from before the move, and no edge holds the property;
  - after a move that the test stops after its first batch, then the restore: the same;
  - after the move, the deletion and the removal: the graph equals the graph that `RebaseBranchQuery` gives for the same data, which the test reads on a second branch with the same changes. T076 removes that query and writes the expected edges in the test;
  - each pass that runs a second time changes nothing.
- [X] T069 [US2] Make the tests that need a rebased graph use `BranchGraphRebaser`, in one commit that holds only this change:
  - add a helper in `backend/tests/helpers/branch_rebase.py` that builds `BranchGraphRebaser` and gives a branch what `Branch.rebase` gives it today, in one call: the move, `branched_from` set to the rebase time, the status `OPEN`, the branch saved, then the deletion and the removal. It does not call `Branch.rebase`;
  - replace each call of `Branch.rebase(db=...)` in the tests by the helper, with no change to an assertion. A search on 2026-12-23 found 68 calls in about 40 files of `backend/tests/component/`, `backend/tests/functional/`, `backend/tests/benchmark/` and `backend/tests/helpers/query_benchmark/`. Do not change a call of `client.branch.rebase`, which is the SDK;
  - a test that needs the whole rebase, with its checks and its schema part, calls `rebase_branch` and is not part of this task;
  - `Branch.rebase` and `RebaseBranchQuery` stay until T076, because the flow still calls them.
- [X] T070 [P] [US2] Update the benchmarks of the graph rebase (`dev/guides/backend/writing-benchmarks.md`):
  - `test_branch_rebase` in `backend/tests/benchmark/test_branch_lifecycle.py` measures the four passes after T069, through the helper. Confirm that it asserts on the rebased graph, so that a broken input fails it;
  - add `backend/tests/query_benchmark/test_branch_rebase_passes.py`, which runs the four passes at 20,000, 200,000 and 400,000 edges, because CI cannot run these sizes. State this reason in the pull request description, with the times and the times of today's rebase from T062 beside them (SC-008).

### The restore of a rebase that fails before `branched_from` moves

- [X] T071 [US2] Create `backend/infrahub/core/rebase/rollback_parts.py` with the rebase's implementation of the two protocols of `backend/infrahub/core/merge/rollback_handler.py`. The component test is in `backend/tests/component/core/rebase/test_rebase_flow.py`:
  - `RebaseGraphReverter` (`GraphReverter`): `revert` runs the restore pass of `BranchGraphRebaser`. `has_started` is always true, because the orchestrator and the ender call the rollback handler only after the first batch of the move can have run. PR 4 adds the deletion of the writes of the steps (T116);
  - `RebaseStateRestorer` (`OperationStateRestorer`): `restore` calls `RebaseBranchStateStore.restore_with_branched_from` with `pre_state.source_branched_from`, which writes `branched_from` and the status in one statement. For a rebase, `source_branched_from` holds the `branched_from` of the rebased branch;
  - a test runs `MergeRollbackHandler` with both, `application=None` and a branch whose move stopped after its first batch, and asserts that the handler returns true and that the edges, the `branched_from`, the status and the stored schema hash of the branch equal those from before the move.

### The order of a rebase

- [X] T072 [US2] Move today's schema part of `rebase_branch` (`backend/infrahub/core/branch/tasks.py`) to a class in `backend/infrahub/core/rebase/combined_schema.py`, with no change to its behaviour, its texts or its errors. PR 4 removes this class (T121). It has one method for each of the three points at which `rebase_branch` runs that code today:
  - the conflict rule (`_rebase_keeps_branch_side`, `_build_unrebasable_conflicts_message`) and the resolutions of the owner lists are in a class of their own, `RebaseConflictChecker` in `backend/infrahub/core/rebase/conflict_checker.py`, which the orchestrator calls before the constraints;
  - before the graph lock: the candidate schema of `MergeSchemaAnalyzer`, the constraints and `_validate_rebase_constraints`;
  - under the graph lock and before the first batch of the move: the schema of the common ancestor and the registry schema of the branch from before the rebase, which the migrations need;
  - after the transaction that moves `branched_from`: the read of the rebased schema, `calculate_migrations` and `SchemaUpdateCoordinator.execute` at the microsecond after the rebase time.
- [X] T073 [US2] Write the unit tests of the order of a rebase in `backend/tests/unit/core/rebase/test_orchestrator.py`, with recording doubles of each collaborator of T075, the ender included. Assert the order of the calls for:
  - a rebase that succeeds: the lock, the start of the state, the announcement, the diff update, the check, the read of the owner lists, the move, the transaction that moves `branched_from`, the migrations, the deletion, the removal, the open of the state, the release of the lock;
  - a state that reads `RUNNING`: a `ValidationError`, and no other call;
  - a `rebase_started_at` that is set: the ender runs before the start of the state;
  - a check that refuses: the state is restored, the error is raised, and no pass runs;
  - an error in the second batch of the move: the rollback handler runs, and the error is raised;
  - an error of the migrations after `branched_from` moved: the deletion, the removal and the open of the state run, then the error is raised, so that the branch is moved and `OPEN`, as today.
- [X] T074 [US2] Create `StoppedRebaseEnder` in `backend/infrahub/core/rebase/stopped_rebase_ender.py`, with `end(*, branch: Branch, user_id: str) -> StoppedRebaseOutcome` and component tests in `backend/tests/component/core/rebase/test_stopped_rebase_ender.py`. `StoppedRebaseOutcome` is an enum: rolled back, finished, status restored, nothing to end. In PR 3 no rebase has an application ([research.md](research.md), R8):
  - `rebase_started_at` is null: nothing to end;
  - `branched_from` is earlier than `rebase_started_at`: the restore pass, then `RebaseBranchStateStore.restore`;
  - `branched_from` is at or after `rebase_started_at`: the deletion and the removal with `branched_from` as the rebase time, then `RebaseBranchStateStore.open_unless_upgrade_needed`. The branch is `OPEN`, or `NEED_UPGRADE_REBASE` when that was its status before the rebase, because no graph migration follows;
  - `end` deletes the global graph lock and the global schema lock when their holder is not an active worker, then takes the global graph lock and calls `end_under_graph_lock`. A caller that holds the global graph lock already calls `end_under_graph_lock`;
  - `end_if_stopped` reads the state first, takes the rebase lock and calls `end`, for the watcher;
  - the tests cover the three cases, and a second call after each one, which ends nothing.
- [X] T075 [US2] Create `RebaseOrchestrator` in `backend/infrahub/core/rebase/orchestrator.py`, with the branch as a constructor argument and `rebase(*, context: InfrahubContext, user_id: str) -> RebaseResult`. `RebaseResult` holds the rebase time and what the flow needs for its events. The order ([plan.md](plan.md), "What a rebase does, in order"):
  - refuse a branch whose apply of a staged schema change runs or stopped, with the gate of the staged apply, before any lock is deleted;
  - read the state with the gate of T066. `RUNNING` raises `ValidationError` with a text that says that a rebase of the branch is running;
  - clear the two diff-update locks of the branch and the rebase lock when their holder is not an active worker, with `StaleLockCleaner.clear_if_holder_dead` (`backend/infrahub/locks/cleaner.py`), then take the rebase lock from the lock registry, with no expiry (`RebaseLocker`). A rebase that an upgrade runs also clears the global graph lock and the global schema lock (`global_locks_to_clear`);
  - when `rebase_started_at` is set, call the ender of T074;
  - call `RebaseBranchStateStore.start`, then announce the refresh of the branches through a collaborator. The flow gives one that sends `RefreshRegistryBranches` on the message bus, and one that sends nothing when `send_events` is false;
  - update the diff through `BranchDiffUpdateRequester` (`backend/infrahub/core/diff/update_requester.py`), which requests it once more when it ends before the rebase started, and which the pre-merge calculation also uses. The rebase time is its end time;
  - run the first method of T072. An error restores the state through the store and is raised;
  - under `lock.registry.global_graph_lock()`: read the nodes of `NodesToCheckForGlobalEdgesQuery`, read the owner lists that the branch keeps (`_read_branch_owner_lists`), run the second method of T072, then run the move;
  - in one transaction: set `branched_from` of the branch to the rebase time and save the branch with `Branch.save`, as `BranchMergeOrchestrator._record_merge_start` sets and saves the fields of a merge; then the write of the owner lists (`_write_branch_owner_lists`), `RebaseSchemaChangeUpdater.update`, built on the transaction as today, and `_retire_agnostic_fields_of_base_changes`. The three helper functions are methods of `BranchedFromMover` (`backend/infrahub/core/rebase/branched_from_mover.py`);
  - refresh the cached branch, then run the third method of T072;
  - run the deletion and the removal, then `RebaseBranchStateStore.open` with the schema hash that the branch object holds, and release the lock;
  - an error after the first batch of the move and before the transaction commits runs `MergeRollbackHandler` with the parts of T071. When the transaction committed although it raised, the ender finishes the rebase;
  - the global graph lock is held until the branch is `OPEN`. State this in the pull request description.
- [X] T076 [US2] Complete `backend/infrahub/core/rebase/factory.py` with `build_rebase_orchestrator` and `build_stopped_rebase_ender`, which build every component of T065 to T075. Then change `rebase_branch` in `backend/infrahub/core/branch/tasks.py`:
  - it keeps its parameters and its refusal while a merge is in progress;
  - it resolves the database, the cache, the component, the message bus and the workflow at its top, builds the orchestrator and calls it;
  - it keeps what follows a successful rebase: the diff of the default branch for the events, the reconciliation of the IPAM data, `migrate_branch`, `DIFF_REFRESH_ALL`, the events, the changelogs and the recomputes;
  - it raises `ValidationError` for a refusal, as today;
  - the upgrade command calls a second flow, `rebase_branch_during_upgrade`, because a command has no worker component and no message bus. It reads the active workers from their heartbeats in the cache. `trigger_rebase_branches` in `backend/infrahub/cli/db.py` writes a heartbeat of the command while it rebases the branches, so that a running worker keeps the locks of the command. It rebases no branch and exits with code 1 when the first heartbeat is not written;
  - both flows run the migrations of the rebase in their own process (`MigrationExecutor.DIRECT`), so that the migrations stop with the rebase;
  - remove `Branch.rebase` and `Branch.rebase_graph` (`backend/infrahub/core/branch/models.py`), `RebaseBranchQuery` (`backend/infrahub/core/query/branch.py`) and `test_rebase_query_reads_the_edges_of_the_branch_by_type`, which tests the removed query. Write the expected edges in the test of T068 that compared the passes with that query. Search `backend/` for a remaining use of the three names.
- [X] T077 [US2] Add the component tests of a whole rebase in `backend/tests/component/core/rebase/test_rebase_flow.py`, `test_rebase_during_upgrade.py` and `test_stopped_rebase_ender.py`, which call `rebase_branch` as `_rebase` of `backend/tests/component/core/test_branch_rebase.py` does:
  - [quickstart.md](quickstart.md), scenario 2: the branch is `OPEN`, no edge of the branch holds the stored start time, the edge of the first value is deleted, and both properties of the branch are null;
  - a rebase refused for a conflict leaves the status that the branch had, for `OPEN`, `NEED_REBASE` and `NEED_UPGRADE_REBASE`;
  - the three points of scenario 7 that have no application: a stop after the status is set and before the check, a stop between two batches of the move, and a stop after the move and during the removal. For each point, one case rebases the branch again and one case calls the ender, with the end state that scenario 7 gives;
  - a stopped rebase whose lock a worker that is not active holds is ended by the next rebase.
- [X] T078 [US2] Run the files of T061 and fix any regression. `test_rebase_schemas_handed_to_the_update_coordinator` and `test_failed_rebase_keeps_the_branch_data` of `backend/tests/component/core/test_branch_rebase.py` change only in what depends on the process that runs the migrations (`MigrationExecutor.DIRECT`)

### The watcher and the mutations

- [X] T079 [US2] Make the merge watcher end the stopped rebases ([research.md](research.md), R8):
  - add the workflow `BRANCH_REBASE_END_STOPPED` to `backend/infrahub/workflows/catalogue.py` and its list `WORKFLOWS`, with a flow in `backend/infrahub/core/branch/tasks.py` that takes a branch name, reads the state again, clears a lock whose holder is not active, takes the rebase lock and calls the ender. A state other than `STOPPED` and `STOPPED_WITHOUT_LOCK` ends the flow with nothing done;
  - after its scan of failed merges, `detect_failed_merges` in `backend/infrahub/tasks/merge_watcher.py` reads `RebaseBranchStateStore.list_started` and submits one run of that workflow for each branch whose state reads `STOPPED` or `STOPPED_WITHOUT_LOCK`. The scan of the rebases is a component of its own, built in the flow;
  - a failure of the ender is logged at each run of the watcher, and the branch stays `NEED_REBASE`;
  - add component tests in `backend/tests/component/core/rebase/test_stopped_rebase_scan.py`: a running rebase gets no run, a stopped one gets one, and a branch with no rebase gets none.
- [X] T080 [US2] Refuse the requests that must wait for the end of a rebase, through `RebaseGate`:
  - `BranchRebase.mutate`: when the state of the branch reads `RUNNING`. A stopped rebase is not refused, because the flow ends it first. It is also refused while the import of a repository on the branch has not finished, unless the status of the branch is `NEED_REBASE`;
  - `BranchDelete.mutate`: when `rebase_started_at` of the branch, read from the database, is set. The text says that the next rebase of the branch or the merge watcher ends the rebase. A branch with the status `DELETING` whose rebase stopped can be deleted;
  - `BranchMerge` and the merge of a proposed change: when `rebase_started_at` of the source branch is set;
  - the deletion task holds the rebase lock of the branch and reads the refusal again (`BranchDeletionGuard`);
  - a write on the branch is refused with the error type of `NEED_REBASE` and a text that names the rebase;
  - the mutations build the gate with `graphql_context.active_service.cache` and `graphql_context.active_service.component`, as `build_staged_apply_gate` is built in `BranchDelete.mutate`.
- [X] T081 [US2] Add the functional tests of [quickstart.md](quickstart.md), scenario 8, in `backend/tests/functional/branch/test_requests_during_a_rebase.py`, with a rebase paused between two batches of the move:
  - a data write and a schema load on the branch are refused with the error type of `NEED_REBASE` and a text that names the rebase;
  - `BranchRebase` and `BranchDelete` are refused;
  - `BranchDelete` is refused after the rebase stopped, and accepted after the stopped rebase was ended.
- [X] T082 [US2] Test what `SchemaChangeBeforeMergeResultCalculate`, `SchemaChangeStagedDiscard` and `ProposedChangeCreate` do on a branch while its rebase is paused, in the file of T081. `ALLOWED_MUTATIONS_ON_NEED_REBASE_BRANCH` in `backend/infrahub/graphql/middleware.py` accepts the three on a `NEED_REBASE` branch, so each is accepted during a rebase. `SchemaChangeBeforeMergeResultCalculate` stores a result that is out of date once the rebase has ended. `SchemaChangeStagedDiscard` deletes the staged schema change. `CoreProposedChangeCreate` creates the proposed change when it is sent on the default branch. PR 3 changes none of them (owner, 2026-12-23)

### Documents and publication of PR 3

- [X] T083 [P] [US2] Add the rebase to the description of `merge_failure_grace_period_seconds` in `backend/infrahub/config.py`. Then run `uv run invoke docs.generate` and `uv run invoke release.gen-config-env --update-docker-file`, and keep the generated files
- [X] T084 [P] [US2] Update the knowledge documents that PR 3 makes out of date:
  - `dev/knowledge/backend/branch-status.md`: `NEED_REBASE` from the start of a rebase until it ends, the two properties of the branch, the rebase lock, the refusals of `BranchRebase` and `BranchDelete`, what ends a stopped rebase, and the limit of the write block (an API worker that has not handled the refresh accepts a write);
  - `dev/knowledge/backend/database-schema.md`: the temporary edge property and the rule that an `OPEN` branch holds no edge with it;
  - `dev/knowledge/backend/async-tasks.md` and `dev/knowledge/backend/merge-failure-recovery.md`: the new workflow and the second scan of the watcher;
  - search `dev/knowledge/backend/` for `RebaseBranchQuery`, `rebase_graph` and `Branch.rebase`, and correct each statement.
- [X] T085 [P] [US2] Update `docs/docs/branches/rebase.mdx` and add the changelog fragments of PR 3 with the `creating-changelog-entries` skill: what a user is refused while a rebase runs, and that a rebase no longer fails on the transaction memory limit for a branch with many changes. Compare each statement with the final diff
- [ ] T086 [US2] Prepare the two pull requests of PR 3. The second one starts from the first one:
  - run `uv run invoke format`, `uv run invoke lint` and `uv run invoke docs.validate`;
  - check that each diff has at most 10,000 changed lines and holds no file of `dev/specs/ifc-3692-replay-migrations-on-rebase/` and no `test_local_ifc3692_*.py` file;
  - name in the summary the "ask first" items: the two properties of the `Branch` vertex, the edge property and the lock namespace;
  - give the measurements of T062 and T070, and the results of T082, in the description;
  - write the description by `dev/guidelines/pull-requests.md`, and push and open the pull request only when the owner asks for it;
  - after it is open, run the `reviewing-pull-requests` skill on its URL.

**Checkpoint**: Every rebase moves the edges of the branch in batches and can be restored until
`branched_from` moves. The schema part of a rebase is unchanged.

---

## Phase 7: PR 4, first part - the checks, the gate and the application of a rebase

**Purpose**: The points that [research.md](research.md) and [plan.md](plan.md) mark as not verified
are tested first, because their results change the tasks that follow. Then the collaborators of the
gate and the records of a rebase are added, each with its tests. The orchestrator does not call
them yet.

**Size of PR 4**: about 7,000 changed lines (estimate of the plan), and at most 10,000. When PR 4
passes 10,000 lines, this phase is one pull request and Phases 8 to 10 are another
([plan.md](plan.md), "PR 4").

### Points to verify before the code of PR 4

- [X] T087 Read the rules that PR 4 adds: `dev/knowledge/backend/schema-change-merge.md`, `dev/knowledge/backend/merge-schema-checks.md`, `dev/knowledge/backend/schema-changes.md`, `dev/knowledge/backend/schema-change-recording.md`, `dev/knowledge/backend/graphql-execution.md` and `dev/guidelines/checks-pipeline.md`. Then run, one session at a time, and record any failure: `backend/tests/unit/core/merge/test_schema_gate.py`, `backend/tests/unit/core/schema_change/replay/`, `backend/tests/component/core/schema_change/test_merge_application_repository.py`, `backend/tests/component/core/schema_change/test_delete_by_branch.py` and `backend/tests/component/graphql/queries/test_schema_change.py`
- [X] T088 [US1] List every text that `MergeSchemaGate.check` can raise for a rebase, with its source: `MERGE_REFUSED_BY_VALIDATIONS_ADVICE` (`backend/infrahub/core/merge/schema_gate.py`), `MERGE_DETAILS_NOT_SAVED_ADVICE` and `MergeConstraintsViolatedError` (`backend/infrahub/exceptions.py`), the refusals of `backend/infrahub/core/schema_change/replay/refusals.py`, the texts of `RenamedFieldChangeDetector` and of `RenamedKindNodeRefusal`, and the texts of the conflict rule. For each text, say whether it fits a rebase or names the merge. Give the list to the owner, and write the texts of a rebase in `backend/infrahub/core/rebase/refusals.py`, which holds the refusal texts of PR 3 ([research.md](research.md), R3; [plan.md](plan.md), "Open points of the plan")
- [X] T089 [US1] Ask the owner what a user does when one side renamed an attribute and the other side changed its value. The answer (owner, 2026-12-25) is in FR-004 of [spec.md](spec.md) and in [research.md](research.md), R4: the rebase is refused when the default branch renamed the attribute, with steps that work, and follows the conflict rule of FR-003 when the branch renamed it. The refusal text of the merge for the first direction gives the same steps
- [X] T090 [US1] Test the read of the stored schema of a branch without processing ([research.md](research.md), Point 4), in `backend/tests/component/core/rebase/test_stored_schema_read.py`. Start from the git-ignored file `backend/tests/component/core/test_local_ifc3692_rebase_after_main_rename.py`. For a branch whose `human_friendly_id`, `display_label`, `display_labels`, `order_by` or `uniqueness_constraints` names an attribute that the default branch renamed, after the graph of the branch is rebased (`rebase_branch_graph` in `backend/tests/helpers/branch_rebase.py`):
  - the read with validation raises, for each of the five properties;
  - a new option of `SchemaManager.load_schema_from_db` (`backend/infrahub/core/schema/manager.py`) reads the schema with no processing and no validation, and returns the stored value of each of the five paths;
  - add the option in this task. Its name starts with a verb when it is a Boolean.
- [X] T091 [US1] Read which migrations write schema vertices, and test what each one does on the stored schema of a rebased branch: `backend/infrahub/core/migrations/schema/node_kind_update.py`, and `schema_attribute_update.py`, `bulk_rewrite_schema_attribute.py`, `delete_element_in_schema.py`, `node_duplicate.py` and `relationship_duplicate.py` in `backend/infrahub/core/migrations/query/`. Record the result in [research.md](research.md), "Runs and reads made for this plan". When a migration of a step of the default branch writes a schema vertex of the branch, report it to the owner before T112
- [X] T092 [US1] Test that a migration runs correctly while the branch holds edges that it closed before the rebase time ([research.md](research.md), Point 8), in `backend/tests/component/core/rebase/test_steps_with_closed_edges.py`: the branch changes one value twice, the graph of the branch is moved with no deletion (`BranchGraphRebaser.move`, then `branched_from` set to the rebase time), and each migration type of SC-004 runs on the node at a later timestamp. When a migration reads a closed edge, report it to the owner: the fallback of Point 8 deletes the closed edges before the move
- [X] T093 [US1] Test the two node sets for the five node rows of FR-006 ([research.md](research.md), R5), in `backend/tests/component/core/rebase/test_scope_resolver.py`. `MigrationNodeScopeResolver.merge_scopes` returns two descriptions, and each migration resolves its description when it runs, which is after the move:
  - assert which nodes `BranchDiffNodesScope` resolves to before the move and after it;
  - assert which nodes `CreatedNodesScope` resolves to when it is built before the move, with the earlier `branched_from`, and resolved after it;
  - the result decides T103: when both descriptions resolve to the same nodes after the move, the resolver of the rebase keeps the two descriptions that it built before the move. Otherwise a new scope type holds node IDs.
- [X] T094 [US2] Test `GraphRollbacker` (`backend/infrahub/core/rollback.py`) for a rebase ([research.md](research.md), R7), in a new file `backend/tests/component/core/rebase/test_rollback_parts.py`:
  - with a target branch that is not the default branch and `RollbackScope.AT_TIMESTAMP`, it deletes what a step wrote on the branch and on the global branch at the timestamp of the step, and nothing else;
  - read in `backend/infrahub/core/query/rollback.py` whether a rollback can cover the global branch alone, which the rebase time needs. When it cannot, T116 adds that;
  - with a step that changed the kind of an attribute, whose new `HAS_VALUE` edge holds a copy of `rebase_previous_from`, the rollback deletes that edge ([research.md](research.md), Point 1).
- [X] T095 [US1] Test whether a schema save on a branch other than the default branch changes `updated_at` and `updated_by` of the schema vertices, in `backend/tests/component/core/merge/test_schema_vertex_metadata.py`. When it does, the rebase gives `MergeSchemaStepApplier` the store of the merge (`SchemaVertexMetadataRepository`). When it does not, the rebase gives it an implementation of `SchemaVertexMetadataStore` that copies nothing (T117)
- [X] T096 [US1] Test the case that [research.md](research.md), R4, marks as not verified, in `backend/tests/component/core/rebase/test_renamed_kind_nodes.py`: the default branch renamed a kind, the branch deleted a node of that kind, and the graph of the branch is rebased. When the branch reads the node after the rebase, the set of changes of T101 gains the deletion
- [X] T097 [US2] Test what a rollback does with the owner lists that a rebase writes at the rebase time in the transaction that moves `branched_from` (difference 5), in `backend/tests/component/core/rebase/test_rollback_parts.py`. [research.md](research.md), R7, does not name them, and never gives the rebase time to `GraphRollbacker` for the branch. Give the owner the result and two options: write the owner lists at a timestamp of their own that the rollback receives with the timestamps of the steps, or give the rebase time to `GraphRollbacker` for the branch after the restore pass. T116 holds the option that the owner chooses
- [X] T098 [US1] Test the two profile cases of run 2 ([plan.md](plan.md), "Open points of the plan"), in `backend/tests/component/core/rebase/test_profile_cases.py`: an attribute set to read-only on a profile, and a changed uniqueness constraint, each with a value that the branch changed. Assert whether the conflict rule refuses the rebase. For a case that is accepted, a second test merges the branch after the rebase and asserts what the default branch holds. Report to the owner whether a step must close the edge that stays open

### The collaborators of the gate

- [X] T099 [US1] Create `RebaseConflictGate` in `backend/infrahub/core/rebase/conflict_gate.py`, an implementation of `DataConflictGate`, with unit tests in `backend/tests/unit/core/rebase/test_conflict_gate.py` on conflicts that the test builds:
  - move `_rebase_keeps_branch_side` and `_build_unrebasable_conflicts_message` from `RebaseConflictChecker` in `backend/infrahub/core/rebase/conflict_checker.py`, with the same texts, and remove that class with its protocol `ConflictChecker` in `backend/infrahub/core/rebase/protocols.py`. The cases of `backend/tests/unit/core/rebase/test_conflict_checker.py` move to the new test file;
  - `RebaseConflictChecker.check` returns the resolutions of the owner lists (`_get_owner_list_resolutions`), and the orchestrator gives them to `BranchedFromMover.read_before_move`. That read goes to `BranchedFromMover`, which reads the owner lists before the move;
  - it raises an error type that `MergeSchemaGate.check` records as a refused application, with today's text;
  - the tests cover a conflict on an attribute with no selection, with the default branch selected and with the branch selected, a conflict in which the default branch's side is a removal, and a conflict on a node.
- [X] T100 [P] [US1] Add the read of the nodes for which the branch holds a relationship edge to `KindNodeChangeRepository` in `backend/infrahub/core/schema_change/kind_node_change_repository.py`, and to `RenamedKindNodeChangeReader` in `backend/infrahub/core/schema_change/protocols.py`: the nodes of the kinds, on the default branch at `branched_from`, for which the branch holds an `IS_RELATED` edge. Add its cases to the component tests of the repository. Confirm that a benchmark covers `KindNodeChangesQuery`, and extend one when none does
- [X] T101 [US1] Add the changed peer to `BranchNodeChange` and `BRANCH_NODE_CHANGE_WORDS` in `backend/infrahub/core/schema_change/replay/renamed_kind_node_detector.py`, with the words `changed the peers of`, and the deletion when T096 requires it. `RenamedKindNodeChangeDetector.detect` runs one read for each change of its set. `build_renamed_kind_node_change_detector` in `backend/infrahub/core/schema_change/factory.py` takes the set as an argument, and the merge passes the added attribute, as today. Add the cases to `backend/tests/unit/core/schema_change/replay/test_renamed_kind_node_detector.py`, with no change to an assertion of the merge (needs T100)
- [X] T102 [P] [US1] Create the implementation of `StagedSchemaChangeReader` that returns nothing, in `backend/infrahub/core/rebase/staged_reader.py`, with one unit test. A staged schema change does not refuse a rebase today ([research.md](research.md), R2)
- [X] T103 [US1] Create `RebaseScopeResolver` in `backend/infrahub/core/rebase/scope_resolver.py`, an implementation of `MergeScopeResolver`, in the form that T093 chose. It is built before the move with the `branched_from` of the branch from before the rebase, and returns the same two sets before the move and after it. Extend the tests of T093 to use it
- [X] T104 [US1] Write the validation records of a step, and create `RebaseValidationRecorder` in `backend/infrahub/core/rebase/validation_recorder.py`, an implementation of `GateValidationRecorder`, with unit tests in `backend/tests/unit/core/rebase/test_validation_recorder.py` and component tests of the write:
  - add to `MergeApplicationRepository` and `MergeApplicationStore` a write of the validation records of the steps of an application. Read first whether a query of `backend/infrahub/core/schema_change/queries/` already writes a validation record under a step, and use it when it fits;
  - the recorder writes the outcomes of each step on the step of the application with the same position, for an accepted plan and for a refused one, and never writes the pre-merge result of the branch;
  - with `application=None` it writes nothing and returns false, so that the refusal says that its details are not stored;
  - [research.md](research.md), R3, does not say what it records when the data constraints could not be validated and a step validation failed. The gate does not call the recorder in that case today. Keep that, and state it in the pull request description.

### The application of a rebase

- [X] T105 [US1] Extend `MergeApplicationRepository` in `backend/infrahub/core/schema_change/merge_application_repository.py`, with component tests in `backend/tests/component/core/schema_change/test_merge_application_repository.py`:
  - `create_merge_application` takes the `branched_from` of the branch of the user, and stores it when the application type of its scope is `rebase` ([data-model.md](data-model.md): "`branched_from`: the `branched_from` of the branch before the rebase"). `MergeSchemaGate._create_application` gives it. A merge stores null, as today;
  - `MergeApplicationDeleteUnappliedQuery` takes the statuses to delete as a parameter, and a new method of the repository and of `MergeApplicationStore` deletes the application of the scope for a branch whatever its status;
  - add `build_rebase_application_repository` to `backend/infrahub/core/schema_change/factory.py`, with the type `rebase` and the property `target_branch`;
  - the tests assert that a rebase application holds the default branch in `source_branch`, the branch in `target_branch`, the rebase time in `at` and the earlier `branched_from`, and that the deletion whatever the status removes an applied rebase application with its steps and their records, and keeps the loads and the merges of the branch.
- [X] T106 [P] [US1] Add the index `schema_change_application_target_branch` on `SchemaChangeApplication(target_branch)` to `backend/infrahub/core/graph/index.py` (`dev/knowledge/backend/database-indexes.md`). Add a test with `backend/tests/helpers/query_plan.py` that the read of the rebase application of a branch starts from this index. Name the index in the summary of the pull request, because a new index is an "ask first" item
- [X] T107 [US1] Make `SchemaChangeDeleteByBranchQuery` in `backend/infrahub/core/schema_change/queries/branch_deletion.py` delete the application of the type `rebase` whose `target_branch` is the deleted branch, with the records of its steps, the validation records attached to it and its steps (FR-012). Add the test of [quickstart.md](quickstart.md), scenario 10, to `backend/tests/component/core/schema_change/test_delete_by_branch.py`: a branch with no schema change of its own, rebased over a default branch that has one, leaves no application, no step, no migration record and no validation record, and the schema change of the default branch is unchanged (SC-007)
- [X] T108 [US1] Add the query `InfrahubSchemaChangeRebaseApplication(branch: String!)` of [contracts/schema-change-rebase.graphql](contracts/schema-change-rebase.graphql):
  - `get_latest_merge_application_node` in `backend/infrahub/graphql/resolvers/schema_change.py` becomes one reader function that takes the repository of the application type, and both resolvers call it;
  - add the resolver and the field in `backend/infrahub/graphql/queries/schema_change.py`, beside `InfrahubSchemaChangeMergeApplication`, and register the field where that one is registered. It requires an authenticated account;
  - write the descriptions of the contract in `backend/infrahub/graphql/types/schema_change.py` and `backend/infrahub/core/schema_change/enums.py`: the type `REBASE`, the type `InfrahubSchemaChangeApplication`, and its fields `target_branch`, `at`, `source_branch`, `branched_from`, `steps` and `final_validations`;
  - name the query in the summary of the pull request, because a new GraphQL query is an "ask first" item.
- [X] T109 [US1] Regenerate and keep the generated files: `uv run invoke schema.generate-graphqlschema`, then `cd frontend/app && pnpm codegen && pnpm codegen:graphql`. Edit none by hand
- [X] T110 [US1] Add the tests of the query to `backend/tests/component/graphql/queries/test_schema_change.py`: an applied, a refused and a rolled-back rebase application with their steps, migrations and validations; null for a branch with no rebase application; the same result on the branch of another request; and an `AuthorizationError` for a request with no authenticated account

**Checkpoint**: The gate of the merge can be built for a rebase, and a rebase application can be
created, read through GraphQL and deleted. No rebase creates one yet. When PR 4 is divided, this is
the end of its first pull request: run T137 for it.

---

## Phase 8: User Story 1 - Rebase a branch when both sides changed the schema (Priority: P1), PR 4: the steps of a rebase

**Goal**: A schema owner rebases a branch that holds schema changes over a default branch that got
schema changes. The branch receives the schema changes of the default branch and keeps its own.
The schema owner and the reviewer view the rebase as one application, with one step for each schema
change and the migrations of each step.

**Independent test**: [quickstart.md](quickstart.md), scenarios 1, 3, 4, 5, 9 and 10: rebase a
branch with two schema loads onto a default branch that got two schema loads and new nodes, compare
the schema and the nodes of the branch with the node table of FR-006, and read the application
through `InfrahubSchemaChangeRebaseApplication`.

### The steps

- [X] T111 [US1] Write the failing test of acceptance scenario 3 of User Story 1 in `backend/tests/component/core/rebase/test_rebase_with_steps.py` ([quickstart.md](quickstart.md), scenario 3): a branch with a schema load, and a default branch with no schema change. The stored schema of the branch after the rebase is identical to the stored schema before it, the IDs of its elements included. The same test asserts that a comparison of two schemas does not report an element whose only difference is its ID ([research.md](research.md), Point 3)
- [X] T112 [US1] Create `SchemaDifferenceSaver` in `backend/infrahub/core/rebase/schema_difference_saver.py`, an implementation of `StepSchemaSaver`, with unit tests in `backend/tests/unit/core/rebase/test_schema_difference_saver.py` ([research.md](research.md), Point 3):
  - the paths of a step come from the difference between `PlannedStep.origin_schema` and `PlannedStep.candidate`, and from `PlannedStep.left_out`;
  - it reads the stored schema of the branch with the option of T090, copies it, sets those paths to the planned values, calculates the difference with the stored schema and saves it at the timestamp of the step, through the schema manager. It keeps the IDs of the stored elements;
  - a step with no such difference writes no schema;
  - it then runs the migrations of the planned schemas of the step through `StepMigrator`;
  - the tests cover a step with no difference, a step with an operation that a rule left out, and a step whose `human_friendly_id` names a field that the default branch renamed.
- [X] T113 [P] [US1] Create `RebaseFinalCheck` in `backend/infrahub/core/rebase/final_check.py`, an implementation of `StepsFinalCheck`, with unit tests in `backend/tests/unit/core/rebase/test_final_check.py`. It reads the stored schema of the branch with validation, loads it into the registry, and compares it with the final schema of the plan. A difference raises `MergeFinalCheckFailedError`, and an error of the read raises `MergeSchemaStepFailedError`, each with the timestamps of the steps
- [X] T114 [US1] Extend `RebaseSchemaChangeUpdater` in `backend/infrahub/core/schema_change/rebase_updater.py` and its store in `backend/infrahub/core/schema_change/repository.py` with what [data-model.md](data-model.md) lists under "What a rebase changes in the stored schema changes of the branch", with unit and component tests beside the existing ones:
  - the names in the stored operations of the branch, for the kinds and the fields that the default branch renamed, which it writes today;
  - "the removal of an operation that a rule of the plan left out, and of a schema change that is left with no operation";
  - "the new versions and parents".
- [X] T115 [US1] Create `RebaseCompletion` in `backend/infrahub/core/rebase/completion.py`, an implementation of `StepsCompletion`, with component tests in `backend/tests/component/core/rebase/test_completion.py`. In one transaction it runs `RebaseSchemaChangeUpdater` and sets the application to `applied`. A failure writes neither, so that a rollback has no change of the stored schema changes to undo (FR-008) (needs T114)

### The wiring

- [X] T116 [US2] Extend `RebaseGraphReverter` in `backend/infrahub/core/rebase/rollback_parts.py` ([research.md](research.md), R7), in the order: `GraphRollbacker` at the timestamp of each step that started on the branch and the global branch, the restore pass, then `GraphRollbacker` at the rebase time on the global branch only. Add what T094 found missing and the option that the owner chose in T097. Extend the tests of T094: after a revert, no edge of the branch or of the global branch starts or ends at a step timestamp or at the rebase time
- [X] T117 [US1] Add to `backend/infrahub/core/rebase/factory.py` the components of a rebase with steps, each built from the classes of the merge with the collaborators of the rebase ([contracts/internal-interfaces.md](contracts/internal-interfaces.md), "Classes that the merge and the rebase share"):
  - `OperationBranches` with the default branch as `source` and the rebased branch as `target`;
  - `MergeSchemaGate` with `RebaseConflictGate`, `RebaseValidationRecorder`, the repository of T105, the advice of T088, and a `BeforeMergeReader` that has the reader of T102, `RebaseScopeResolver` and a detector of T101 with the set of changes of the rebase;
  - `RenamedFieldChangeDetector` in `backend/infrahub/core/schema_change/replay/renamed_field_detector.py` takes the sides whose rename refuses the operation, as a required `frozenset[ConflictSide]`. `build_renamed_field_change_detector` takes the set as an argument. The merge passes both sides, with no change to an assertion of the merge, and the rebase passes `ConflictSide.DEFAULT_BRANCH` only (FR-004). Add the case of the rebase to `backend/tests/unit/core/schema_change/replay/test_renamed_field_detector.py`;
  - `SchemaReplayStepRunner` with `SchemaDifferenceSaver` and `StepMigrator`. The step migrator gets a `SchemaUpdateMigrationRunner` with `MigrationExecutor.DIRECT`, as `build_rebase_orchestrator` builds one for the combined calculation in PR 3, so that the migrations of a step stop with the rebase and run in the upgrade command, which has no worker. The merge builds its runner with `MigrationExecutor.WORKFLOW`;
  - `MergeSchemaStepApplier` with `RebaseFinalCheck`, `RebaseCompletion`, `RebaseScopeResolver` and the metadata store that T095 chose;
  - `MergeRollbackHandler` with `RebaseGraphReverter`, `RebaseStateRestorer` and a `MergeApplicationCloser` on the repository of T105. In PR 3 `build_rebase_orchestrator` gives the closer the repository of the merge, because no rebase has an application.
- [X] T118 [US1] Update the unit tests of `backend/tests/unit/core/rebase/test_orchestrator.py` for the order of a rebase with steps, then change `RebaseOrchestrator` in `backend/infrahub/core/rebase/orchestrator.py` ([plan.md](plan.md), "What a rebase does, in order"):
  - step 2: after the ender, delete the earlier rebase application of the branch whatever its status;
  - step 5: call the gate with the rebase time as `merge_at`. A refusal restores the state and is raised. An accepted plan with no step creates no application;
  - step 6: build the resolver of the node sets before the first batch. `RebaseSchemaChangeUpdater.update` leaves the transaction that moves `branched_from`;
  - steps 7 to 9: call `MergeSchemaStepApplier.apply` with the result of the gate;
  - steps 10 and 11 as in PR 3, with the schema hash of the registry schema that the final check loaded;
  - a failure between the first batch of the move and the first closing transaction runs the rollback handler, with the application of the rebase and the timestamps of the steps that started. Read `BranchMergeOrchestrator._roll_back` and `build_failed_merge_application` in `backend/infrahub/core/merge/orchestrator.py` for the form. This replaces the end of PR 3 that finishes a rebase whose migrations failed (`RebaseOrchestrator._finish_moved_branch`);
  - give every failure after the first batch of the move to the ender of T119, so that `RebaseOrchestrator._end_failed_move` and `StoppedRebaseEnder.end_under_graph_lock` no longer hold the same comparison of `branched_from` with the time of the rebase;
  - `RebaseResult` gains the application ID or none, and what the rebase changed in the schema of the branch;
  - decide with the owner how the work that follows a rebase runs when the rebase raises or stops after the point from which it is finished and not rolled back, for example in the deletion of the closed edges. This includes a rebase whose task is cancelled during the migrations, which leaves the branch `OPEN` with some of the migrations run. In PR 3 the branch is then opened with no event, no reconciliation of the IPAM data, no recompute, no profile refresh, no `migrate_branch` and no refresh of the diffs. `_rebase_branch` submits the reconciliation of the IPAM data, and the two flows call `_migrate_rebased_branch` and `_send_rebase_events`, only when the rebase returns. `dev/knowledge/backend/branch-status.md` and `docs/docs/branches/rebase.mdx` state this limit.
- [X] T119 [US2] Extend `StoppedRebaseEnder` in `backend/infrahub/core/rebase/stopped_rebase_ender.py` for a rebase that has an application ([research.md](research.md), R8), with its unit tests in `backend/tests/unit/core/rebase/test_stopped_rebase_ender.py` and its component tests:
  - it reads the rebase application of the branch, and ignores one that was created before `rebase_started_at`;
  - `running` or `failed`: the rollback handler, which the ender takes as a collaborator, with the `at`, the `branched_from` and the step timestamps of the application. This removes two limits of PR 3 that `dev/knowledge/backend/branch-status.md` states: a rebase that fails or stops after `branched_from` moved stays moved, and each process keeps the schema that it held for the branch;
  - `applied`: the deletion, the removal, and `RebaseBranchStateStore.open_unless_upgrade_needed`, as for a finished rebase of PR 3. A branch that an upgrade marked keeps `NEED_UPGRADE_REBASE`, because `migrate_branch` has not run (FR-009);
  - no application: as in PR 3;
  - the rollback handler needs `PreMergeState.target_schema_changed_at`, which is the `schema_changed_at` of the branch from before the rebase. The orchestrator holds it in memory, and the ender of another process does not (difference 16). Test first whether a step changes `schema_changed_at` of the rebased branch in the database. When it does, ask the owner where a rebase stores the earlier value: a merge stores `pre_merge_destination_schema_changed_at` on the source branch, and a new property of the `Branch` vertex is an "ask first" item;
  - `MergeRollbackHandler`, `RebaseGraphReverter` and `RebaseStateRestorer` take the branch as a constructor value, and `build_stopped_rebase_ender` in `backend/infrahub/core/rebase/factory.py` takes none. Give the factory the branch: the flow `end_stopped_rebase` in `backend/infrahub/core/branch/tasks.py` then reads the branch before it builds the ender;
  - decide with the owner whether `SchemaChangeStagedDiscard` stays accepted during a rebase (T082).
- [X] T120 [US1] Change `rebase_branch` and `rebase_branch_during_upgrade`, which share `_rebase_branch`, in `backend/infrahub/core/branch/tasks.py`, and `trigger_rebase_branches` in `backend/infrahub/cli/db.py` ([contracts/internal-interfaces.md](contracts/internal-interfaces.md), "Errors"):
  - the flow maps `MergeSchemaChangesRefusedError`, `MergeRefusedError`, `MergeConflictsUnresolvedError` and `MergeConstraintsViolatedError` to a `ValidationError` with the text of the refusal;
  - a rebase that rolled back raises `MigrationFailureError` with the failed step and its error;
  - the events and the changelogs read what the rebase changed in the schema from `RebaseResult`, in place of the migrations of the combined calculation;
  - `_rebase_branch_and_report`, which `trigger_rebase_branches` calls for each branch, catches the same two error types as today. Add a test that a rolled-back rebase of one branch is reported as failed and that the next branch is rebased, to `backend/tests/component/core/rebase/test_rebase_during_upgrade.py`, beside the two tests of that form.
- [X] T121 [US1] Remove the combined calculation from the rebase (FR-011):
  - delete `backend/infrahub/core/rebase/combined_schema.py` (`CombinedSchemaRebaser` and `SchemasBeforeRebase`), with its protocol `SchemaRebaser` in `backend/infrahub/core/rebase/protocols.py`, its unit tests in `backend/tests/unit/core/rebase/test_combined_schema.py` and its double in `backend/tests/unit/core/rebase/helpers.py`;
  - search `backend/` for `MergeSchemaAnalyzer`. Delete `backend/infrahub/core/merge/schema_analyzer.py` when no code other than a test uses it, and say so in the pull request description;
  - replace `test_rebase_schemas_handed_to_the_update_coordinator` in `backend/tests/component/core/test_branch_rebase.py`, and `_build_schema_analyzer` and its users in `backend/tests/integration/schema_lifecycle/test_schema_rebase.py`, by tests of what the branch holds after the rebase. No test asserts that a class is no longer called.

### The tests of User Story 1

- [X] T122 [US1] Add [quickstart.md](quickstart.md), scenario 1, to `backend/tests/component/core/rebase/test_rebase_with_steps.py`: two schema loads on each side, nodes created on the default branch after the branch was created, and nodes created and changed on the branch. Assert each expected result of the scenario, and that T111 passes
- [X] T123 [US1] Add the tests of SC-004 in `backend/tests/component/core/rebase/test_rebase_migration_scope.py`: for each migration type and each node row of FR-006, whether the migration ran on the node and what the node holds afterwards. Use one parametrized test with one case for each pair, and start from the git-ignored file `backend/tests/component/core/migrations/schema/test_local_ifc3692_main_migrations_after_rebase.py`, with its data created through the node API. Include a relationship removal and a migration of branch-local and of branch-agnostic data, which run on every node
- [X] T124 [US1] Add the tests of FR-014 in `backend/tests/component/core/rebase/test_rebase_after_a_rename.py` ([quickstart.md](quickstart.md), scenario 4; `dev/specs/ifc-3623-replay-migrations-on-merge/tasks.md`, "Follow-up: the rebase after a rename"):
  - a branch with no change is rebased after the default branch renamed an attribute, a relationship and a kind, and its nodes hold their values under the new name;
  - a branch whose `human_friendly_id` names the renamed attribute;
  - the default branch renames `model` to `hw_model`, the branch changed the label of `model`, and the stored operation of the branch names `hw_model` after the rebase.
- [X] T125 [US1] Add one test for each refusal in `backend/tests/component/core/rebase/test_rebase_refusals.py` ([quickstart.md](quickstart.md), scenario 5; SC-006). Each asserts that the data, the schema, the `branched_from` and the status of the branch are unchanged, that the application reads `refused` with the text that the flow raised, and that the text names what the user does next:
  - each refusal of the plan (FR-002), from `dev/knowledge/backend/schema-change-merge.md`, "The plan";
  - each case and each direction of FR-004, with the removed kind that has relationships, and the kind rename with a changed peer;
  - the default branch renamed an attribute whose value the branch changed: refused with no selection, with the default branch selected and with the branch selected. After the value was set back on the branch, the rebase is accepted, and the value can be set again under the new name. The same steps for the peer of a relationship;
  - the branch renamed an attribute whose value the default branch changed: refused with no selection and with the default branch selected, with the text of FR-003. With the branch selected, the rebase is accepted, the branch reads its own value under the new name, and a merge of the branch is accepted and gives that value to the default branch;
  - the branch renamed a relationship whose peers the default branch changed, for a relationship of cardinality many, which no run holds (FR-004);
  - the default branch removed an attribute that the branch changed (run 5);
  - a node that the branch created and that breaks a constraint that the default branch added (FR-013): the refusal names the constraint, the element and the number of failing nodes.
- [X] T126 [US1] Add the tests of FR-003 for a schema conflict, in `backend/tests/component/core/rebase/test_rebase_schema_conflicts.py`: both sides change the label of one attribute. With no selection and with the default branch selected, the rebase is refused. With the branch selected, the rebase is accepted, the branch keeps its value, and the step of the default branch records its operation as left out because of the conflict. After the schema owner loads the value of the default branch on the branch, the rebase is accepted
- [X] T127 [US1] Add the tests of SC-001 in `backend/tests/component/core/rebase/test_rebase_validations.py`: the steps to reproduce IFC-3121, and one test for each of the three rebase limits of `dev/knowledge/backend/merge-schema-checks.md`, "Limits". Confirm on the branch of PR 3 that each of the three fails there, and say so in the pull request description

---

## Phase 9: User Story 2 - A rebase that fails leaves the branch as it was (Priority: P2), PR 4: the rollback of the steps

**Goal**: A schema owner whose rebase fails in a step gets the branch back with the data, the
schema, the `branched_from` and the status from before the rebase, and can write to it. The
reviewer reads that the rebase was rolled back.

**Independent test**: [quickstart.md](quickstart.md), scenario 6 and the points of scenario 7 that
have an application.

- [X] T128 [US2] Add the tests of SC-003 in `backend/tests/component/core/rebase/test_rebase_rollback.py`, with the rebase of T122 and a migration that fails: one case for each of the four steps and one for the final check. Assert each expected result of [quickstart.md](quickstart.md), scenario 6. Compare the edges of the branch and of the global branch before the rebase and after the rollback, the edge of the first value of the node that changed a value twice included
- [X] T129 [US2] Add the points of [quickstart.md](quickstart.md), scenario 7, that have an application to `backend/tests/component/core/rebase/test_stopped_rebase_ender.py`: a stop between two batches of the move, a stop during a step, and a stop after the first closing transaction during the deletion or the removal. For each point, one case rebases the branch again and one case calls the ender. Add a case in which a step fails while the rollback of an earlier stopped rebase runs: the branch stays `NEED_REBASE`, and the next call rolls back again
- [X] T130 [US2] Add the test of acceptance scenario 4 of User Story 2 (FR-007) to `backend/tests/component/core/rebase/test_rebase_rollback.py`: after two failed rebases and one successful rebase, the branch holds one rebase application, the applied one. After one more rebase that is rolled back, it holds only the rolled-back one. After a rebase that ends with no step, it holds none
- [X] T131 [US2] Extend `backend/tests/functional/branch/test_requests_during_a_rebase.py` with a rebase paused in a step: the four requests that T081 sends (a data write, a schema load, `BranchRebase` and `BranchDelete`) are refused, and `InfrahubSchemaChangeRebaseApplication` returns the application with the status `RUNNING`

---

## Phase 10: Tests with the full stack, documents and publication of PR 4

- [X] T132 Add the integration tests with the full stack in `backend/tests/integration/schema_lifecycle/test_schema_rebase_steps.py` (Constitution IV):
  - a rebase with steps, read through `InfrahubSchemaChangeRebaseApplication`;
  - a rebase that rolls back, then a write on the branch;
  - a rebase followed by a merge, for scenario 1 and for both accepted cases of acceptance scenario 5 of User Story 1 (SC-005). The merge is accepted, its plan holds no step for a schema change that the rebase applied ([research.md](research.md), R11), and the default branch holds the expected values.
- [X] T133 Leave the steps of a rebase of another branch out of the `steps` of a schema change (owner), in `SchemaChangeStepWithApplicationPageQuery` (`backend/infrahub/core/schema_change/history_reader.py`), with its count, and out of the migrations that an operation caused. A rebase changes the branch of the user and not the default branch, so a schema change of the default branch does not list it. A step of a rebase of the branch that holds the schema change stays. Correct the description of `steps` in `backend/infrahub/graphql/types/schema_change.py`, and add the test to `backend/tests/component/graphql/queries/test_schema_change.py`: after a branch was rebased over a schema change of the default branch, `InfrahubSchemaChange` returns the same steps and the same count for that schema change as before, and the schema changes of the branch list their step of the rebase. Done with T108 to T110

- [X] T134 [P] Update the knowledge documents that PR 4 makes out of date, and add the new one:
  - `dev/knowledge/backend/schema-change-rebase.md`, new: the order of a rebase, the two node sets, the write of the schema differences of a step, the final check, the two closing transactions, the rollback, and the records of a rebase. Add it to the list of `backend/AGENTS.md`, with the sentence that says when to load it;
  - `dev/knowledge/backend/schema-changes.md`: "What a rebase writes", the line `rebase` exists but no code writes it, the index, and "Deleting a branch";
  - `dev/knowledge/backend/merge-schema-checks.md`: "Which constraints a rebase runs in which view" and the three rebase limits of "Limits";
  - `dev/knowledge/backend/branch-status.md`: "What ends a stopped rebase" for a rebase that has an application, the rollback of a rebase that fails or stops after `branched_from` moved, and the known limits that PR 4 removes or changes (the migrations that a stopped rebase had not run, the schema that each process keeps, and the work that follows a rebase, by the decision of T118);
  - `dev/knowledge/backend/schema-change-merge.md`, `dev/knowledge/backend/diff-conflicts.md` and `dev/knowledge/backend/schema-load.md`: each statement about the rebase that PR 4 made wrong;
  - search `dev/knowledge/backend/` for `CombinedSchemaRebaser`, `RebaseConflictChecker`, `MergeSchemaAnalyzer`, `_end_failed_move` and `_finish_moved_branch`, and correct each statement.
- [X] T135 [P] Update `docs/docs/branches/rebase.mdx` and `docs/docs/branches/resolve-conflicts.mdx`, and add the changelog fragments of PR 4 with the `creating-changelog-entries` skill: one for the ordered schema changes at rebase and their records, and one for each defect that a user could notice and that PR 4 fixes (IFC-3697, IFC-3121). Compare each statement with the final diff. Run `uv run invoke docs.lint`:
  - in `rebase.mdx`, PR 3 wrote the steps of a rebase, "A rebase that stopped" and "Limits of the schema checks at rebase". Correct what a rebase does when it fails or stops after it moved `branched_from`, and remove each limit of the schema checks that T127 shows fixed;
  - correct the fragment of PR 3 `changelog/+rebase-stopped-is-ended.changed.md` in place, because it is not released (decision 13): it says that a rebase that stopped after it moved `branched_from` is completed without the schema migrations that it had not run.
- [X] T136 Confirm the benchmark coverage of each query that PR 4 adds or changes: the read of the changed peers, the deletion of an application whatever its status, the deletion of the records of a branch, the write of the validation records of a step and the stored schema read without processing. Add `backend/tests/benchmark/intensive/test_rebase_schema_changes.py`, as `test_merge_schema_changes.py` of the same directory measures a merge, and name the label `ci/run-intensive-benchmarks` in the pull request description
- [ ] T137 Prepare PR 4:
  - run `uv run invoke format`, `uv run invoke lint` and `uv run invoke docs.validate`;
  - check that the diff has at most 10,000 changed lines. When it has more, divide it at the checkpoint of Phase 7 into two pull requests, each with its tests and documents;
  - check that the diff holds no file of `dev/specs/ifc-3692-replay-migrations-on-rebase/` and no `test_local_ifc3692_*.py` file;
  - name in the summary the "ask first" items: the index, the GraphQL query, and the property of the `Branch` vertex when T119 adds one;
  - give in the description the results of T088 to T098, and each answer of the owner;
  - write the description by `dev/guidelines/pull-requests.md`, and push and open the pull request only when the owner asks for it;
  - after it is open, run the `reviewing-pull-requests` skill on its URL.

**Checkpoint**: User Stories 1 and 2 are complete. The combined calculation is no longer part of a
rebase.

---

## Phase 11: User Story 3 - Rebase a branch that was open at the upgrade (Priority: P3), PR 5: the upgrade rebase

**Goal**: A schema owner rebases a branch that was created before the upgrade, when schema changes
were not stored. The rebase builds the schema changes that are missing and applies them as steps. A
later merge applies only the schema changes of the branch to the default branch.

**Independent test**: [quickstart.md](quickstart.md), scenario 12: rebase a branch with the status
`NEED_UPGRADE_REBASE` whose schema, and the schema of the default branch, changed before the
upgrade. Read the application of the rebase, then merge the branch and read the steps of the merge.

**Size**: about 3,000 changed lines (estimate of the plan), and at most 10,000.

**The interfaces of this phase are not written yet.**
[contracts/internal-interfaces.md](contracts/internal-interfaces.md) states no class for FR-010,
and [research.md](research.md), R12, marks the plan of the steps as not verified. T138 and T139
come before every other task of this phase.

- [ ] T138 [US3] Read `SchemaReplayPlanner.plan_direction` (`backend/infrahub/core/schema_change/replay/planner.py`), `MergeSchemaPlanBuilder` (`backend/infrahub/core/merge/schema_plan_builder.py`), `RebaseSchemaChangeUpdater._replace_schema_changes` (`backend/infrahub/core/schema_change/rebase_updater.py`) and `update_core_schema` (`backend/infrahub/cli/db.py`). Record in [research.md](research.md), R12:
  - how the planner takes the steps of FR-010, which come from four lists: the schema changes built for the default branch, the schema change of the core schema update, the stored schema changes of the default branch, and the schema changes built for the branch;
  - how the rebase finds the time of the upgrade on the default branch, which the design documents do not state;
  - how the schema change of the core schema update is validated today;
  - what the upgrade rebase builds for a branch that keeps `NEED_UPGRADE_REBASE` after the end of a stopped rebase finished it (`RebaseBranchStateStore.open_unless_upgrade_needed`). Its `branched_from` is then later than the upgrade, its schema changes with the source `upgrade` can already be stored, and step 2 of the next rebase removes the application that owns the schema changes built for the default branch. The design documents do not state it.
- [ ] T139 [US3] Write the interfaces of FR-010 into [contracts/internal-interfaces.md](contracts/internal-interfaces.md) from the result of T138, with one class for each part and a collaborator or a value where the upgrade rebase differs from a rebase. Ask the owner to review them before T140. Do not add a second class for a part that a rebase has ([research.md](research.md), R2)
- [ ] T140 [US3] Write the failing component tests of User Story 3 in `backend/tests/component/core/rebase/test_upgrade_rebase.py`, with the helpers of `backend/tests/component/core/test_rebase_schema_change_records.py` (`_set_older_graph_version`):
  - acceptance scenario 1: the steps of the rebase are, in this order, the schema changes built for the default branch, the schema change of the core schema update, the stored schema changes of the default branch, and the schema changes built for the branch;
  - the schema changes built for the branch are applied schema changes of the branch with the source `upgrade`, and hold only what the branch changed;
  - the rebase of a branch that changed its schema before the upgrade, when no schema change is stored for either branch since `branched_from` and the default branch did not change its schema: the plan holds one step for each schema change built for the branch, the rebase creates an application, and the completion stores the schema changes of the branch. The plan of PR 4 has no step in this case, so `MergeSchemaStepApplier.apply` returns before the completion, the branch gets the current graph version, and a later merge drops the schema changes of the branch without an error;
  - the same branch when the default branch has a stored schema change since `branched_from`, such as the one of the core schema update: the final check passes, because the plan holds the schema changes built for the branch. The rebase of PR 4 is rolled back by its final check in this case;
  - a branch from before the upgrade that has no schema change of its own, with no schema change on the default branch: the rebase has no step, creates no application and stores no schema change;
  - no read of the applied schema changes of a branch returns a schema change built for the default branch;
  - acceptance scenario 3: for an attribute that takes the name that another attribute had, two attributes that exchange their names, and a kind that takes the name that another kind had, the rebase is refused before any write, the error tells the user to make the changes of the branch again on a new branch, and the branch keeps the status `NEED_UPGRADE_REBASE`;
  - an upgrade rebase that stopped after its first closing transaction is finished by the ender, the branch keeps `NEED_UPGRADE_REBASE`, and the next rebase of the branch gives the result that T139 states for this case.
- [ ] T141 [US3] Store a schema change that an application owns ([data-model.md](data-model.md), "Schema change that an application owns"), in `backend/infrahub/core/schema_change/models.py`, `backend/infrahub/core/schema_change/record_serializer.py`, `backend/infrahub/core/schema_change/cypher_names.py` and `backend/infrahub/core/schema_change/merge_application_repository.py`, with component tests:
  - "It is a `SchemaChange` record with its operations, with no `branch` property";
  - the edge `OWNS_SCHEMA_CHANGE`, from the application to the schema change. The owner has not approved this name, so name it in the summary of the pull request;
  - the schema changes are created with the application, before its steps are linked to them;
  - "It is deleted with its application": in the deletion of an application whatever its status (T105) and in `SchemaChangeDeleteByBranchQuery` (T107).
- [ ] T142 [US3] Build the schema changes that are not stored, before the rebase, with `SchemaDifferenceOperationBuilder` (`backend/infrahub/core/schema_change/difference_builder.py`), in the class that T139 names, with unit tests:
  - one or two for the changes of the default branch between `branched_from` and the upgrade;
  - one or two for the changes of the branch, from the difference between the schema of the default branch at `branched_from` and the schema of the branch before the move, also when no schema change is stored for either branch;
  - when the difference cannot be stated as one or two schema changes, raise the refusal with the advice of `REUSED_NAME_REBASE_ADVICE` (`backend/infrahub/core/schema_change/rebase_updater.py`), before any write.
- [ ] T143 [US3] Plan the steps of an upgrade rebase in the order of FR-010, in the form that T139 states. The step of the core schema update is validated as the core schema update validates it. Add the unit tests of the order and of a refusal in each of the four lists
- [ ] T144 [US3] Make the completion of an upgrade rebase replace the loads of the branch by the schema changes built for the branch, in the first closing transaction (`RebaseCompletion`, `backend/infrahub/core/rebase/completion.py`, and `RebaseSchemaChangeUpdater`). The completion runs only for a rebase with an application, so the schema changes built for the branch must be in the plan before the gate stores the application. A rollback before that transaction leaves the loads of the branch as they were
- [ ] T145 [US3] Wire the upgrade rebase in `backend/infrahub/core/rebase/factory.py` and `backend/infrahub/core/rebase/orchestrator.py`. The API flow `rebase_branch` and the flow of the upgrade command `rebase_branch_during_upgrade` both reach it through `_rebase_branch` (`backend/infrahub/core/branch/tasks.py`):
  - a branch whose graph version is lower than `SCHEMA_CHANGE_RECORDS_GRAPH_VERSION`, or that has none, takes the path of the upgrade rebase, as `RebaseSchemaChangeUpdater.update_from_steps` selects it today. The selection does not depend on the stored schema changes, so a branch whose plan would have no step takes this path too;
  - a refused or rolled-back upgrade rebase restores `NEED_UPGRADE_REBASE` from `status_before_rebase`;
  - `migrate_branch` runs after the application closes (`_migrate_rebased_branch`) and keeps today's behaviour when it fails (FR-008).
- [ ] T146 [US3] Update `backend/tests/component/core/test_rebase_schema_change_records.py` for the new records of an upgrade rebase, and the test of `trigger_rebase_branches` (`backend/infrahub/cli/db.py`) in that file: a branch whose schema changes cannot be built is reported as failed, and the next branch is rebased
- [ ] T147 [US3] Update `backend/tests/functional/schema_change/test_rebase_then_merge_schema_changes.py` for acceptance scenario 2: after the upgrade rebase, the merge plans steps only for the schema changes built for the branch. Remove the `xfail` marks of the two tests of `TestMergeOfABranchThatWasOpenAtTheUpgrade`: the branch whose plan has steps in PR 4, and the branch whose plan has none, which renamed an attribute
- [ ] T148 [US3] Add the integration test of [quickstart.md](quickstart.md), scenario 12, in `backend/tests/integration/schema_lifecycle/test_schema_upgrade_rebase.py`: rebase, read the application, merge, and read the steps of the merge
- [ ] T149 [P] [US3] Update `dev/knowledge/backend/schema-change-rebase.md` and `dev/knowledge/backend/schema-changes.md` for the upgrade rebase and the schema changes that an application owns, search `docs/docs/` for the pages that describe the rebase of a branch after an upgrade and correct them (PR 3 changed `community.mdx`, `enterprise.mdx` and `overview.mdx` of `docs/docs/deploy-manage/maintain-upgrade/upgrade/`), and add the changelog fragment with the `creating-changelog-entries` skill
  - `changelog/+upgrade-rebase-schema-changes.changed.md` says that this rebase stores the schema changes of the branch. Until T144 that is false for a rebase whose plan has no step: check the fragment against the code, and remove that condition from "Schema change of a rebased branch" in `schema-changes.md` and from the limits of `schema-change-rebase.md`
  - Move the text of `docs/docs/branches/rebase.mdx` that a user needs only because of an upgrade to a guide under `docs/docs/release-notes/deprecation-guides/`, and leave one linking sentence on the page, as `docs/AGENTS.md` requires. The text starts at "For a branch created on a version of Infrahub that did not store schema changes" and ends before "Values to check after a rebase". Correct it first for what the upgrade rebase of this phase changes
- [ ] T150 [US3] Prepare PR 5: the same checks as T137, with the edge `OWNS_SCHEMA_CHANGE` named in the summary as an "ask first" item

**Checkpoint**: The three user stories are complete, and all the pull requests can be released
together.

---

## Phase 12: After all the pull requests

- [ ] T151 Run the tests of each scenario of [quickstart.md](quickstart.md) once on the last branch of the stack, one Docker-backed session at a time, and compare the result with each success criterion SC-001 to SC-008 of [spec.md](spec.md). Do not run the whole component suite, which CI runs
- [ ] T152 Give the owner the list of [spec.md](spec.md), "Changes this specification needs in other documents", with the text to change in each one: the description of IFC-3692, the F3 section of the design document, IFC-3697, IFC-3121, [idea-brief.md](idea-brief.md), and `dev/specs/ifc-3623-replay-migrations-on-merge/spec.md` and its `contracts/internal-interfaces.md`. Change a Jira issue or the design document only when the owner asks for it
- [ ] T153 Update [plan.md](plan.md), [research.md](research.md) and [data-model.md](data-model.md) in place, with no dated note, for what the code changed: each "not verified" point that a task of this file settled, each proposed name that the owner approved, and the Jira key of decision 3 when it is known. Search the whole directory for each changed statement

---

## Dependencies & Execution Order

### Pull requests

- PR 1 (Phase 2) needs only the setup of Phase 1. It changes `core/query/node.py`,
  `core/migrations/query/attribute_rename.py` and `core/diff/enricher/labels.py`, which no later
  pull request changes.
- PR 2 (Phases 3 and 4) needs only the setup of Phase 1.
- PR 3 (Phases 5 and 6) needs PR 2: its restore uses `GraphReverter` and `OperationStateRestorer`,
  and its state reader uses the lock namespace of `StagedApplyStateReader`. Its second pull request
  needs its first.
- PR 4 (Phases 7 to 10) needs PR 3. When it is divided, Phase 7 is the first pull request, and
  Phases 8 to 10 are the second.
- PR 5 (Phase 11) needs PR 4.
- Phase 12 needs all the pull requests.

### User stories

- User Story 1: PR 1 delivers FR-015, FR-016 and the diff update of the removed kind. PR 4 delivers
  the ordered steps, the records and the refusals (Phases 7 and 8).
- User Story 2: PR 3 delivers the write block, the restore of a rebase with no step and the end of
  a stopped rebase that has no application. PR 4 delivers the rollback of the steps and the end of
  a stopped rebase that has an application (Phase 9). Phase 9 needs the steps of Phase 8.
- User Story 3: PR 5. It needs the steps of User Story 1 and the rollback of User Story 2.

### Inside PR 1

- T003, then T004, then T005.
- T006 after T003, then T007, then T008. T006 comes after T005, because its last case reads a value
  whose kind was changed.
- T009 needs T007 for its second measurement.
- T010 and T011, then T012.
- T013 and T014 after the fixes. T015 is last.

### Inside PR 2

- T017 comes before T020 and T029, which use the value that it adds.
- T018 to T021 in order, because they change the same class. T022 after T020.
- T023 and T024, then T025, then T026.
- T027 and T028, then T029, then T030. T029 comes after T026, because both change the same test files.
- T031 and T032, then T033, then T034.
- T035, then T036. T037 and T038 need no other task, but all three
  change `backend/infrahub/core/schema_change/factory.py`, so they are not marked `[P]`.
- T017, T018, T020, T029 and T033 all change `backend/infrahub/core/merge/builder.py`. T025, T035, T037,
  T038 and T050 all change `backend/infrahub/core/schema_change/factory.py`. When several people do
  them, agree on the order of these two files.
- T039 ends the first commit. T040 to T046 are the second commit, in order. T047 to T052 are the
  third commit, in order.

### Inside PR 3

- T062 comes before T067, which uses the form of a batch that it chose, and before T076, which
  removes the query that it measures.
- T063, then T064, then T065, then T066.
- T067, then T068, then T069, which is one commit. T070 needs T069.
- T071 needs T065 and T068.
- T074 needs T065 and T068. T072, T073 and T074, then T075, which calls the ender of T074. T076
  needs T075. T077 and T078 need T076.
- T079 needs T074. T080 needs T066. T081 and T082 need T076 and T080.
- T065, T067 and T076 all change `backend/infrahub/core/query/branch.py`. T066 and T076 both change
  `backend/infrahub/core/rebase/factory.py`. T072, T075, T076 and T079 all change
  `backend/infrahub/core/branch/tasks.py`.
- T083 to T085 after the code. T086 is last.

### Inside PR 4

- T088 to T098 come before the tasks that their results change: T089 before T125; T090 before T112
  and T113; T091 and T092 before T112; T093 before T103; T094 and T097 before T116; T095 before
  T117; T096 before T101; T098 before T125.
- T099, T100, T102 and T106 need no other task of Phase 7. T101 needs T100. T103 needs T093.
- T104 and T105 change the same repository file, so they run in order. T107 and T108 need T105.
  T109 needs T108, and T110 needs T109.
- T111 before T112. T114, then T115. T112, T113, T115 and T116, then T117, then T118.
- T119 needs T116 and T118. T120 needs T118. T121 needs T120.
- T122 to T127 need T121. T128 to T131 need T122. T132 needs T128.
- T134 to T136 after the code. T137 is last.

### Inside PR 5

- T138, then T139, then T140.
- T141 and T142, then T143, then T144, then T145.
- T146 to T148 need T145. T149 after the code. T150 is last.

## Parallel examples

```text
# PR 1: two defects with no shared file
Task: "T004 to T008: the reads of a value on a branch and the attribute rename"
Task: "T010 to T012: the labels of the diff after a removed kind"

# PR 2, first commit: new files that no other task changes
Task: "T023 step_migrator.py"
Task: "T024 step_schema_saver.py"
Task: "T027 steps_final_check.py"
Task: "T028 steps_completion.py"
Task: "T032 state_restorer.py"

# PR 3: after the graph rebaser exists
Task: "T070 the benchmarks of the four passes"
Task: "T071 rollback_parts.py"
Task: "T074 stopped_rebase_ender.py"

# PR 4, Phase 7: components with no shared file
Task: "T099 conflict_gate.py of the rebase"
Task: "T100 the read of the changed peers"
Task: "T102 staged_reader.py"
Task: "T106 the index"

# PR 4, Phase 8: components with no shared file
Task: "T112 schema_difference_saver.py"
Task: "T113 final_check.py"
Task: "T114 and T115 the stored schema changes and completion.py"
```

Tests that start Neo4j run one session at a time, also when the tasks are done in parallel.

## Delivery strategy

1. PR 1 and PR 2 are merged into `develop`. Each fix of PR 1 helps a schema owner without the rest
   of the work.
2. PR 3 is the next deliverable, in two pull requests. After the second one, a rebase of a branch with many changes no longer fails
   on the memory of one transaction, and a rebase that fails before `branched_from` moves leaves
   the branch as it was.
3. PR 4 starts with the points that are not verified (T088 to T098), because five of them can
   change the design: the read of the stored schema, the migrations that write schema vertices,
   the closed edges, the node sets and the owner lists. Stop and ask the owner when one of them
   gives a result that the design documents do not expect.
4. PR 5 starts with its interfaces (T138 and T139), which the owner reviews before the code.
5. All the pull requests are released together ([plan.md](plan.md), decision 13).

## Notes

- Comments and docstrings hold one sentence on the reason, and name no ticket, no requirement ID and
  no other class or method (`dev/guidelines/code-doc-style.md`). Test names follow the same rule.
- No test asserts that code no longer calls a method. Each test asserts a result.
- A decision that a task leaves to the owner is asked as one question, with a short example, and
  the work that does not need the answer continues.
- A correction to a design document of this directory is made in place, and stays out of the diff
  of each pull request.

---
description: "Tasks for pull requests 1 and 2 of ordered schema changes at rebase"
---

# Tasks: Ordered schema changes at rebase, pull requests 1 and 2

**Input**: Design documents from `dev/specs/ifc-3692-replay-migrations-on-rebase/`

**Prerequisites**: [plan.md](plan.md), [spec.md](spec.md), [research.md](research.md),
[data-model.md](data-model.md), [contracts/internal-interfaces.md](contracts/internal-interfaces.md),
[quickstart.md](quickstart.md)

**Scope**: This file holds the tasks of PR 1 (defect fixes) and PR 2 (the merge classes prepared for
a second operation) of the plan's "Delivery order". PRs 3, 4 and 5 have no tasks yet. They are added
later, with IDs that follow the last ID of this file.

**Tests**: Included. The specification has a "Verify" line for FR-015 and FR-016, and the plan
requires each pull request to hold its own tests. In PR 1 each test is written first and fails
before the fix.

**Organization**: Each phase is one pull request, or a part of one.

- PR 1 is a part of User Story 1: FR-015, FR-016 and the removed kind of FR-004.
- PR 2 holds no rebase code and completes no user story. PR 3 needs it, so it is the foundational
  phase for the later pull requests. It comes after PR 1 in this file because PR 1 does not need it.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel, because it changes different files and needs no incomplete task
- **[US1]**: The task belongs to User Story 1. Only PR 1 tasks have a story label.

## Path conventions

- Paths start at the repository root.
- A task names a class, a method or a function, and never a line number.
- Names of new files and classes are proposals and can change in review.

## Differences between the design documents and the code

The code was read for these tasks on 2026-12-22. No test was run. The tasks follow the "Task" lines
below where the design documents say something else.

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

---

## Phase 1: Setup

**Purpose**: The rules and the state of the tests before any change

- [ ] T001 Read the rules that apply to both pull requests: `dev/guidelines/backend/python.md`, `dev/guidelines/backend/naming.md`, `dev/guidelines/backend/component-design.md`, `dev/guidelines/backend/testing.md`, `dev/guidelines/backend/exceptions.md`, `dev/guidelines/code-doc-style.md`, `dev/knowledge/backend/query-pattern.md`, `dev/knowledge/backend/ownership.md`, `dev/knowledge/backend/schema-change-merge.md` and `dev/knowledge/backend/schema-changes.md`
- [ ] T002 Run the existing test files that PR 1 extends, one session at a time, and record any failure that exists before the change: `backend/tests/component/core/test_node_query.py`, `backend/tests/component/core/migrations/schema/test_attribute_name_update.py`, `backend/tests/component/core/migrations/schema/test_owner_field_migrations.py`, `backend/tests/component/core/resource_manager/test_number_pool_attribute_rename.py`, `backend/tests/component/core/diff/test_diff_labels_enricher.py`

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

- [ ] T003 [US1] Create `backend/tests/component/core/test_branch_value_reads.py` with its fixtures and helpers:
  - a default branch with a stored schema (`store_default_branch_schema` of `backend/tests/helpers/schema_load.py`) and one kind `TestingWidget` with the attributes `name` (Text, unique) and `color` (Text, optional), loaded with `load_schema_file` of `backend/tests/component/core/schema_change/helpers.py`;
  - a helper that rebases the branch with `infrahub.core.branch.tasks.rebase_branch` and `send_events=False`;
  - a helper that returns an attribute as `NodeManager.get_one` and as a GraphQL query return it;
  - a helper that returns the open edges of one type that a branch holds on an attribute of a node, with status, value and start time.
  - Start from the git-ignored files `backend/tests/component/core/test_local_ifc3692_branch_value_reads.py` and `backend/tests/component/core/test_local_ifc3692_rebase_data_conflict.py`. Copy what is needed, replace printed observations with assertions, create data through the node API, and do not import from these files.

### FR-015: the value of an attribute whose kind the branch changed

- [ ] T004 [US1] Add the failing test for FR-015 to `backend/tests/component/core/test_branch_value_reads.py`: create a node with `color` = `red` on the default branch, create a branch, change the kind of `color` from Text to TextArea on the branch. Assert that the branch holds one active and one deleted `HAS_VALUE` edge with the same start time, and that the node manager and the GraphQL query return `red`. Then rebase the branch and assert the same two reads. Run it and confirm that it fails because the reads return no value
- [ ] T005 [US1] Add `r.status ASC` as the third key of the two orders of `NodeListGetAttributeQuery.query_init` in `backend/infrahub/core/query/node.py` that lack it: the order in the `CALL (n, a)` block that selects the `HAS_ATTRIBUTE` edge, and the order in the `CALL (a)` block that selects the `HAS_VALUE` edge. The full order is `branch_level DESC, from DESC, status ASC`. Then run T004, `backend/tests/component/core/test_node_query.py` and `backend/tests/component/core/migrations/schema/test_attribute_kind_update.py`

### FR-016: a rename on the branch after a value change on the branch

- [ ] T006 [US1] Add the failing tests for FR-016 to `backend/tests/component/core/test_branch_value_reads.py`. In each one, change a property of `color` on the branch, rename `color` to `paint` on the branch, assert, rebase the branch, and assert again:
  - value `red` to `green`: `paint` has exactly one active `HAS_VALUE` edge on the branch, to `green`, and both reads return `green`;
  - protected flag false to true: `paint` has exactly one active `IS_PROTECTED` edge on the branch, to true, and the node manager returns true;
  - two owners and two sources set on the branch in place of an inherited owner and an inherited source: `paint` has both new owners and both new sources, and not the inherited ones;
  - rename after the rebase: change the value on the branch, rebase, then rename, so that every edge of the branch starts at one time when the rename runs. Both reads return `green`;
  - kind change, then rename: change the kind of `color` from Text to TextArea on the branch, rebase, then rename, so that an active and a deleted value edge start at one time. Both reads return `red`.
  - Record which cases fail before T007. The value case must fail. The result of the flag case before the fix is not known.
- [ ] T007 [US1] Change `AttributeRenameQuery` in `backend/infrahub/core/migrations/query/attribute_rename.py`:
  - for `HAS_VALUE` and `IS_PROTECTED`, copy to the new attribute only the latest edge of the type across all peers, and only when it is active;
  - for every other edge type (`HAS_ATTRIBUTE`, `HAS_OWNER`, `HAS_SOURCE`, `HAS_OWNER_SOURCE`, `IS_RESERVED`), keep the latest edge for each peer;
  - keep the end of the old attribute as it is: every edge that is the latest for its peer and active is shadowed or closed, also when it is not copied, so that the edges stored on the old attribute do not change;
  - use the order `branch_level DESC, from DESC, status ASC` in the new selection, in the selection for each peer, and in the two orders of `render_selection` (`IS_PART_OF` and `HAS_ATTRIBUTE`), which lack the status today.
- [ ] T008 [US1] Run T006 and the tests of every user of the query, one Docker-backed session at a time, and fix any regression in `backend/infrahub/core/migrations/query/attribute_rename.py`: `backend/tests/component/core/migrations/schema/test_attribute_name_update.py`, `backend/tests/component/core/migrations/schema/test_owner_field_migrations.py`, `backend/tests/component/core/resource_manager/test_number_pool_attribute_rename.py`, and the tests of `Migration012RenameTypeAttributeData` (`backend/infrahub/core/migrations/graph/m012_convert_account_generic.py`) in `backend/tests/component/core/migrations/graph/test_012.py`
- [ ] T009 [P] [US1] Add a benchmark of an attribute rename on a branch in `backend/tests/benchmark/test_attribute_rename.py`, because no benchmark runs `AttributeRenameQuery`. Follow `dev/guides/backend/writing-benchmarks.md`: a dataset fixture with `scope="module"` whose nodes have a value changed on the branch, one checked run before the measure, `NBR_WARMUP` warm-up runs, then `aio_benchmark`. Alternate between two attribute names so that each run renames every node. Run it with the query from before T007 and after it, and record both times for the pull request description. `NodeListGetAttributeQuery` needs no new benchmark: `backend/tests/benchmark/test_nodemanager_reads.py` runs it

### The diff update after the default branch removed a kind that has relationships

- [ ] T010 [P] [US1] Add a failing test to `backend/tests/component/core/diff/test_diff_labels_enricher.py`: enrich a diff that holds a node with a relationship, whose kind the schema of the diff branch does not hold. Cover the diff of the default branch (`diff_branch_name` equal to `base_branch_name`), where the label of the relationship is an empty text, and the diff of a branch whose base branch still holds the kind, where the label comes from the schema of the base branch
- [ ] T011 [P] [US1] Create `backend/tests/component/core/test_removed_kind_conflict.py`, starting from the git-ignored file `backend/tests/component/core/merge/test_local_ifc3692_removed_kind.py`. The branch changes `color` of a node from `red` to `green`, and the default branch removes the kind. Run four cases: rebase and merge, each for a kind with a relationship to a peer and for a kind without one. Assert for each:
  - the operation is refused for the conflict on the node. The rebase error contains `contains conflicts with the default branch that must be addressed before rebasing`, and the merge error contains `contains conflicts with the default branch`;
  - the branch is `OPEN`, its `branched_from` did not move, and it still reads `green`.
  - Confirm that the two cases with a relationship fail before T012 with `Unable to find the schema`.
- [ ] T012 [US1] Change `DiffLabelsEnricher._update_relationship_labels` in `backend/infrahub/core/diff/enricher/labels.py` so that it reads the schema of the diff branch only when `self.db.schema.has` returns true for the kind, as it does for the base branch. When neither branch holds the kind, the label is an empty text. Then run T010 and T011. If another part of the diff update raises for the same kind, fix it in this pull request and add its case to T011

### Documents and publication of PR 1

- [ ] T013 [P] [US1] Add three changelog fragments of the type `fixed` with the `creating-changelog-entries` skill, one for each defect, in `changelog/+attribute-kind-change-value-on-branch.fixed.md`, `changelog/+attribute-rename-after-value-change.fixed.md` and `changelog/+removed-kind-with-relationships-diff.fixed.md`. Each one says what a user reads after the fix and in which condition the defect happened. Compare each statement with the final diff
- [ ] T014 [P] [US1] Update the knowledge documents that PR 1 makes incomplete: describe in `dev/knowledge/backend/ownership.md` or `dev/knowledge/backend/database-schema.md`, whichever already describes the rename of an attribute, that a rename copies one value edge and one protected flag edge, and the latest edge for each owner and source. When no document describes it, change none and say so in the pull request description
- [ ] T015 [US1] Prepare PR 1:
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

- [ ] T016 Run the test files of the classes that this commit changes and record any failure that exists before the change: `backend/tests/unit/core/merge/`, `backend/tests/unit/core/schema_change/`, then `backend/tests/component/core/merge/test_rollback_handler.py`, `backend/tests/component/core/merge/test_orchestrator.py`, `backend/tests/component/core/merge/test_orchestrator_step_failure.py` and `backend/tests/component/core/schema_change/test_merge_application_repository.py`
- [ ] T017 Create `backend/infrahub/core/merge/operation_branches.py` with the frozen dataclass `OperationBranches`, and its tests in `backend/tests/unit/core/merge/test_operation_branches.py`:
  - it holds `source`, the branch whose changes the operation brings in, and `target`, the branch that the operation writes;
  - it raises `ValueError` unless exactly one of the two has `is_default` true;
  - its properties `user_branch` and `default_branch` return the two branches by role;
  - the tests cover a merge (the branch of the user as `source`), a rebase (the default branch as `source`), a pair of two default branches and a pair with none;
  - `build_branch_merge_orchestrator` in `backend/infrahub/core/merge/builder.py` builds it once and gives it to `build_merge_schema_gate` and `build_merge_schema_step_applier`. When both branches have the same name, it first raises the `ValidationError` that `GraphMerger.merge` raises today (`Unable to merge the branch '<name>' into itself`), so that the user does not get the `ValueError`. `GraphMerger.merge` keeps its own check;
  - update the direct call of `build_merge_schema_gate` in `backend/tests/component/core/diff/test_coordinator_lock.py`;
  - the tests that build a gate or a step applier give their default branch `is_default=True`. `backend/tests/unit/core/merge/test_schema_step_applier.py` does not today.

#### The gate

- [ ] T018 In `backend/infrahub/core/merge/schema_gate.py`, give `build_refusal_text` a required argument for the advice that ends a refusal by validations, and give `MergeSchemaGate` a constructor value for it. `build_merge_schema_gate` in `backend/infrahub/core/merge/builder.py` passes `MERGE_REFUSED_BY_VALIDATIONS_ADVICE`. Update the calls in `backend/tests/unit/core/merge/test_schema_gate.py`, and add a test there that a refusal by validations ends with the advice that the gate was given
- [ ] T019 Create `backend/infrahub/core/merge/gate_validation_recorder.py` with the merge's implementation of the protocol below, which is declared in `backend/infrahub/core/merge/schema_gate.py`:
  - `GateValidationRecorder.record(*, reading: BeforeMergeReading, validation: BeforeMergeValidation, application: CreatedMergeApplication | None, user_id: str) -> bool`, which records the validation and returns whether its details are stored;
  - the merge's implementation takes `node_id_reader`, `migration_counter`, `record_builder` and `result_store`, holds the body of `MergeSchemaGate._store_result`, and names the branch from the reading;
  - it stores the pre-merge result only when `validation.refuses_merge` is true, and otherwise stores nothing and returns true, because no detail is missing.
- [ ] T020 Change `MergeSchemaGate` in `backend/infrahub/core/merge/schema_gate.py` to use the recorder in place of `_store_result` and its four collaborators, and build it in `build_merge_schema_gate` in `backend/infrahub/core/merge/builder.py`:
  - for a refusal by validations: create the application, call the recorder with it, build the refusal text from the returned value, then close the application as `refused` with that text;
  - when the application cannot be created: log `merge.schema_gate.refused_application_not_created`, call the recorder with `application=None`, then raise the refusal;
  - for an accepted plan: create the application when the plan has steps, then call the recorder;
  - when the data validation raises `ImpactValidationError` after a step failed: do not call the recorder, and add `MERGE_DETAILS_NOT_SAVED_ADVICE`, as today;
  - refusals of the plan and of the conflict gate do not call the recorder;
  - `OperationBranches` replaces `source_branch` and `destination_branch`. The reader gets `user_branch` and `default_branch`, the deletion of unapplied applications and the conflict gate get `user_branch`, and the application gets `source` and `target`. Rename the parameter `source_branch` of `DataConflictGate.check` in `backend/infrahub/core/merge/conflict_gate.py`, and of its double in `backend/tests/unit/core/merge/helpers.py`, to `branch`. The log events keep the keys `source_branch` and `destination_branch`;
  - an unexpected error of the recorder now leaves a `running` application. Confirm in `BranchMergeOrchestrator._roll_back` (`backend/infrahub/core/merge/orchestrator.py`) that the rollback closes it.
- [ ] T021 Update `backend/tests/unit/core/merge/test_schema_gate.py` for the new order. The writes of a refusal by validations are: create the application, read the node IDs, count the migrations, store the result, close the application. The six tests whose order assertion changes are:
  - `test_check_stores_a_refused_application_and_raises_for_a_validation_that_failed`
  - `test_failure_to_store_the_result_preserves_the_refusal`
  - `test_count_propagates_cancellation_and_unexpected_errors`
  - `test_unexpected_store_error_propagates`
  - `test_data_constraint_refusal_reports_whether_the_validation_was_saved`
  - `test_application_write_failure_preserves_the_constraint_error_and_saved_details`
  - Change no other assertion. Assert in the last one that the result is stored although the application was not created. Add one test that the recorder of an accepted merge with steps receives the created application.
- [ ] T022 Add a component test to `backend/tests/component/core/merge/test_orchestrator.py`: when the storage of the pre-merge result raises an error that the gate does not handle, the merge fails, its application is closed as `rolled_back`, and the branch is `OPEN`. When an existing test already covers an error between the creation of the application and the first write of the merge, extend that test instead

#### The step runner

- [ ] T023 [P] Create `backend/infrahub/core/schema_change/replay/step_migrator.py` with a class that holds `migration_runner` and the body of `SchemaReplayStepRunner._migrate`, with the same arguments and the same `MigrationError`
- [ ] T024 [P] Create `backend/infrahub/core/schema_change/replay/step_schema_saver.py` with the merge's implementation of `StepSchemaSaver`. It takes `candidate_builder`, `executor` and `schema_manager` and holds the body of `SchemaReplayStepRunner._save_and_migrate`. The method is `save_and_migrate(*, step_id: str, step: PlannedStep, target_branch: Branch, at: Timestamp, node_scope: MigrationNodeScope, operation_ats: Sequence[Timestamp], context: InfrahubContext, user_id: str) -> None`
- [ ] T025 Change `SchemaReplayStepRunner` in `backend/infrahub/core/schema_change/replay/step_runner.py` to take a schema saver, a step migrator and `step_records`. It keeps the status writes and the present order: it raises the `ValueError` for a step without planned schemas before it stores the step as `running`. Declare the `StepSchemaSaver` protocol there. Wire both classes in `build_schema_replay_step_runner` in `backend/infrahub/core/schema_change/factory.py` (needs T023 and T024)
- [ ] T026 Update the construction of the runner, with no change to an assertion, in `backend/tests/unit/core/schema_change/replay/test_step_runner.py`, `backend/tests/unit/core/merge/test_schema_step_applier.py`, `backend/tests/component/core/merge/helpers.py` and `backend/tests/component/core/merge/test_merge_holds_the_graph_lock.py`. Run the two unit test files

#### The step applier

- [ ] T027 [P] Create `backend/infrahub/core/merge/steps_final_check.py` with the merge's implementation of `StepsFinalCheck.check(*, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp]) -> None`. It takes `validation_runner`, `records`, `schema_manager` and the target branch, and holds the body of `MergeSchemaStepApplier._run_final_check`. It reads the schema after the last step from the registry, and the schema at `branched_from` from `gate_result.plan.ancestor_schema`. It raises `MergeSchemaStepFailedError` and `MergeFinalCheckFailedError` as today
- [ ] T028 [P] Create `backend/infrahub/core/merge/steps_completion.py` with the merge's implementation of `StepsCompletion.complete(*, application_id: str, gate_result: MergeSchemaGateResult, step_timestamps: Sequence[Timestamp], user_id: str) -> None`. It takes `records`, `version_resolver`, `lock_registry` and the target branch, and holds the body of `MergeSchemaStepApplier._complete`
- [ ] T029 Change `MergeSchemaStepApplier` in `backend/infrahub/core/merge/schema_step_applier.py`, and its wiring in `build_merge_schema_step_applier` in `backend/infrahub/core/merge/builder.py` (needs T027 and T028):
  - `OperationBranches` replaces `source_branch` and `destination_branch`. The steps write to `target`, and `scope_resolver.merge_scopes` gets `user_branch` as `branch` and `default_branch`;
  - the final check and the completion are collaborators. Declare the two protocols there;
  - `records` stays for `get_failed_migration`. `validation_runner`, `version_resolver` and `lock_registry` leave the applier;
  - the check that a plan with steps has an `ancestor_schema` stays in `apply`, before the first step;
  - `apply` reads the registry schema that it compares for its return value after the final check.
- [ ] T030 Update the construction of the applier, with no change to an assertion, in `backend/tests/unit/core/merge/test_schema_step_applier.py`, `backend/tests/component/core/merge/helpers.py` (`FixedMergeSchemaStepApplier`, `step_applier_with`, `FailingValidationRunner` and the failures at the final check and at the copies) and `backend/tests/component/core/merge/test_merge_holds_the_graph_lock.py`. Run the unit test file and `backend/tests/component/core/merge/test_orchestrator_step_failure.py`

#### The rollback handler

- [ ] T031 In `backend/infrahub/core/diff/merger/merger.py`, rename the property `DiffMerger.merge_started` to `has_started`, and the method `rollback(merge_started_at, step_timestamps)` to `revert(*, started_at, step_timestamps)`, so that the class satisfies `GraphReverter`. Do not rename `Branch.merge_started_at`. Update the callers in the tests:
  - `backend/tests/component/core/diff/test_merge_failure_rollback.py`
  - `backend/tests/component/core/migrations/schema/test_all_migrations_rollback.py`
  - in `backend/tests/component/core/diff/merge/`: `test_target_branch_migration.py`, `test_delete_edge_cases.py`, `test_sequential_rel_property_updates.py`, `test_manual_conflict_resolution.py`, `test_relationship_set_to_null.py`, `test_conflict_resolved_source.py`, `test_conflict_resolved_base.py`, `test_ownership_merge.py` and `test_clean_merge.py`
- [ ] T032 [P] Create `backend/infrahub/core/merge/state_restorer.py` with the merge's implementation of `OperationStateRestorer.restore(*, pre_state: PreMergeState, user_id: str) -> None`. It takes the database, the source branch, `merge_write_blocker` and the logger. It holds the end of `MergeRollbackHandler.rollback`: it restores `branched_from` and `OPEN`, saves the branch and refreshes its cached copy, then lifts the write protection. A failure to save the branch is raised. A failure to lift the write protection is logged and not raised
- [ ] T033 Change `MergeRollbackHandler` in `backend/infrahub/core/merge/rollback_handler.py`, and its wiring in `build_branch_merge_orchestrator` in `backend/infrahub/core/merge/builder.py` (needs T031 and T032):
  - `diff_merger` becomes a `GraphReverter` with `has_started: bool` and `revert(*, started_at: Timestamp, step_timestamps: Sequence[Timestamp]) -> None`. Declare the protocol there;
  - the restorer replaces `source_branch`, `merge_write_blocker` and `db`. The handler logs a failure of the restorer with today's message and returns false;
  - `destination_branch` becomes `target_branch`;
  - `PreMergeState.destination_schema_changed_at` becomes `target_schema_changed_at`. Update both places in `BranchMergeOrchestrator._capture_pre_merge_state` in `backend/infrahub/core/merge/orchestrator.py`;
  - the handler still raises nothing but a cancellation, still runs the revert, the realignment and the close under the global schema lock, and still realigns the schema only when `has_started` is true.
- [ ] T034 Update the construction of the handler and of `PreMergeState`, with no change to an assertion, in `backend/tests/component/core/merge/test_rollback_handler.py`, `backend/tests/component/core/merge/test_orchestrator.py`, `backend/tests/component/core/merge/helpers.py` (`RollbackHandlerOfAStoppedWorker`) and `backend/tests/component/core/diff/test_merge_failure_rollback.py`, and in any other test file that a search for `PreMergeState(` or `merge_started=` finds. Run the four files, and the files of T031, one Docker-backed session at a time

#### The application repository, the state reader and the detector

- [ ] T035 In `backend/infrahub/core/schema_change/merge_application_repository.py`, add a frozen dataclass for the application scope, which holds the application type (`SchemaChangeApplicationType`) and the property that names the branch of the user. Restrict the property to a closed set of names, because it is written into the Cypher text. `MergeApplicationRepository` takes the scope as a required constructor value and uses it in:
  - `create_merge_application`, for the application type. It keeps its two branch parameters and stores what it is given;
  - `MergeApplicationQuery`, for the type and the property, in place of the fixed `merge_type` and `source_branch`;
  - `MergeApplicationDeleteUnappliedQuery`, for the property, and for a new filter on the application type in each of its four `MATCH` clauses.
  - `build_merge_application_repository` in `backend/infrahub/core/schema_change/factory.py` passes the scope of a merge, so the calls of the factory do not change.
  - The parameter `source_branch` of `delete_unapplied_merge_applications`, `get_merge_application`, `get_latest_merge_application` and `get_latest_merge_summary` becomes `branch`, the branch of the user, because the scope names the property that it is compared with. Update `MergeApplicationStore` in `backend/infrahub/core/schema_change/protocols.py`, the doubles in `backend/tests/helpers/merge_application_doubles.py`, and each call that a search for these four names in `backend/` finds. The method names stay.
- [ ] T036 Run `backend/tests/unit/core/schema_change/test_merge_application_repository.py` and `backend/tests/component/core/schema_change/test_merge_application_repository.py` with no change to an assertion. Update only the direct construction of the repository in `RepositoryFailingAtTheCopies` and `fail_at_the_write_of_the_copies` in `backend/tests/component/core/merge/helpers.py`
- [ ] T037 Give `StagedApplyStateReader` in `backend/infrahub/core/schema_change/staging/apply_state.py` the lock namespace as a required constructor value. `build_staged_apply_state_reader` in `backend/infrahub/core/schema_change/factory.py` passes `SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE`. Update the constructions in `backend/tests/unit/core/schema_change/staging/test_apply_state.py`, `test_discarder.py` and `test_staged_applier.py` of the same directory. Add a test to `test_apply_state.py` that a reader built with another namespace reads the lock of that namespace and not the lock of a staged apply
- [ ] T038 Give `RenamedKindNodeChangeDetector` in `backend/infrahub/core/schema_change/replay/renamed_kind_node_detector.py` a required constructor value: the set of change types of the branch that count for a kind that the default branch renamed. In PR 2 the type of the set has one member, the added attribute, because no read exists for another one. `RenamedKindNodeRefusal` builds the words `added an attribute to` from the set and gives the same text as today. `build_renamed_kind_node_change_detector` in `backend/infrahub/core/schema_change/factory.py` passes the set of a merge. Update the construction in `backend/tests/unit/core/schema_change/replay/test_renamed_kind_node_detector.py` with no change to an assertion
- [ ] T039 Run the unit tests of this commit together: `uv run pytest backend/tests/unit/core/merge backend/tests/unit/core/schema_change`. Then commit the work as the first commit of PR 2 when the owner asks for a commit

### Commit 2: `branch` of an application becomes `target_branch`

Values that [data-model.md](data-model.md) and [research.md](research.md) R14 set: for a load and an
apply, `target_branch` is the branch of the load or the apply and `source_branch` is null; for a
merge, `source_branch` is the merged branch and `target_branch` is the default branch.
`SchemaChange.branch` and `SchemaChangeImpact.branch` keep their name. No graph migration is
written, because the property is not in a release.

- [ ] T040 Rename the field `SchemaChangeApplication.branch` to `target_branch` in `backend/infrahub/core/schema_change/models.py`, and the stored property in `application_to_properties` and `application_from_properties` in `backend/infrahub/core/schema_change/record_serializer.py`. Update each place that creates an application: `create_schema_change` and the start of a staged apply in `backend/infrahub/core/schema_change/repository.py`, and `create_merge_application` in `backend/infrahub/core/schema_change/merge_application_repository.py`. Rename the parameter `branch` of `create_merge_application` to `target_branch` in `backend/infrahub/core/schema_change/protocols.py`, in the double in `backend/tests/helpers/merge_application_doubles.py`, in `MergeSchemaGate._create_application` in `backend/infrahub/core/merge/schema_gate.py`, and in each call in the tests
- [ ] T041 Rename the property in the Cypher that selects an application by it: the two matches of `SchemaChangeDeleteByBranchQuery` in `backend/infrahub/core/schema_change/queries/branch_deletion.py`, and the match of the loads in `SchemaChangeDeleteLoadsOfBranchQuery` in `backend/infrahub/core/schema_change/queries/rebase.py`. Then search `backend/infrahub/core/schema_change/` for each use of the application label, including `history_reader.py`, `impact_repository.py` and `queries/`, and confirm that none reads `branch` of an application
- [ ] T042 Rename the GraphQL field `InfrahubSchemaChangeApplication.branch` to `target_branch` in `backend/infrahub/graphql/types/schema_change.py`, with a description that says it is the branch that the schema changes were applied to and, for a merge, the default branch. Update `build_schema_change_application_node` and the comparison with `parent.application.branch` in `backend/infrahub/graphql/resolvers/schema_change.py`
- [ ] T043 Regenerate and keep the generated files: `uv run invoke schema.generate-graphqlschema` for `schema/schema.graphql`, then `cd frontend/app && pnpm codegen && pnpm codegen:graphql` for `frontend/app/src/shared/api/graphql/generated/`. Edit none by hand
- [ ] T044 Update the name of the field in the tests, with no other change to an assertion:
  - unit: `backend/tests/unit/core/schema_change/test_record_serializer.py`, `backend/tests/unit/core/schema_change/helpers.py`, `backend/tests/unit/core/merge/test_application_closer.py`, `backend/tests/unit/core/merge/test_orchestrator.py`, `backend/tests/unit/core/merge/helpers.py`, `backend/tests/unit/graphql/resolvers/test_schema_change.py`
  - helpers: `backend/tests/helpers/schema_change.py`, `backend/tests/helpers/schema_load.py`, `backend/tests/component/core/schema_change/helpers.py`
  - component: `test_repository.py`, `test_history_reader.py`, `test_delete_by_branch.py` and `test_merge_application_repository.py` in `backend/tests/component/core/schema_change/`, `backend/tests/component/core/merge/test_failure_detection.py`, `backend/tests/component/core/merge/test_orchestrator.py`, `backend/tests/component/graphql/queries/test_schema_change.py`, `backend/tests/component/graphql/queries/test_schema_change_before_merge_result.py`
  - functional and integration: each query in `backend/tests/functional/schema_change/`, `backend/tests/integration/` and `backend/tests/integration_docker/` that selects `branch` of an application
  - Change only what is about an application. Many of these files also name the `branch` of a schema change or of an impact.
- [ ] T045 Add a test of the scope to `backend/tests/component/core/schema_change/test_merge_application_repository.py`. Build a second repository with the type `SchemaChangeApplicationType.REBASE` and the property `target_branch`. On one branch, store a load, a refused merge of the branch, and a refused application that the second repository creates with the default branch as `source_branch` and the branch as `target_branch`. Assert that each repository reads only its own application, and that the deletion of the unapplied applications by each repository deletes only its own and keeps the load
- [ ] T046 Run the unit test files of T044, then its component test files and `backend/tests/component/core/schema_change/test_merge_application_repository.py`, one Docker-backed session at a time. Then commit the work as the second commit of PR 2 when the owner asks for a commit

### Commit 3: the time of a reading is a required argument

- [ ] T047 Add failing tests of a reading at a time to `backend/tests/component/core/merge/test_schema_plan_builder.py`. Load a schema change on the default branch and one on the branch, take a time, load one more schema change on each side, then build the plan at that time. Assert:
  - the plan has one step for each schema change applied at or before the time and none for the later ones;
  - `branch_version` and `default_branch_version` are the highest versions at the time;
  - `schema_hash` and `default_branch_schema_hash` equal the hashes of the two schemas at the time;
  - for a default branch whose only schema change after `branched_from` is later than the time, the plan has no step for it and names the version from before `branched_from`;
  - a plan built at a time after every schema change equals the plan of today.
- [ ] T048 Make the read of the applied schema changes return what a reading at a time needs. In `SchemaChangeAppliedListQuery` (`backend/infrahub/core/schema_change/queries/applied.py`) and `AppliedSchemaChanges` (`backend/infrahub/core/schema_change/repository.py`), add the highest version of the branch applied at or before `applied_at_or_before`, or the highest version when the range has no such bound. `highest_version` keeps its meaning. Both values come from the one query, because `test_plan_reads_the_schema_changes_of_both_sides_in_one_query` asserts one query. Update the fake readers in `backend/tests/unit/core/schema_change/helpers.py` and `backend/tests/unit/core/merge/helpers.py`, and add a case to the tests of `list_applied_schema_changes` in `backend/tests/component/core/schema_change/test_repository.py`
- [ ] T049 Make `at: Timestamp` a required argument of `MergeSchemaPlanBuilder.build` in `backend/infrahub/core/merge/schema_plan_builder.py` and of `MergeSchemaPlanSource.build` in `backend/infrahub/core/schema_change/protocols.py` (needs T048):
  - rename its parameters `source_branch` and `destination_branch` to `branch` and `default_branch` in both, because the plan is the same for a merge and a rebase;
  - `_read_applied_schema_changes` gives `applied_at_or_before=at` to both ranges;
  - for each branch, when `highest_version` equals the highest version at the time, no schema change was applied after the time, and the builder reads `current_schemas.read_schema` as today. Otherwise it reads `schema_reader.load_schema(branch=..., at=at)`;
  - `branch_version` and `default_branch_version` are the highest versions at the time.
- [ ] T050 Make `at: Timestamp` a required argument of `BeforeMergeReader.read` in `backend/infrahub/core/schema_change/before_merge/reader.py` and of `BeforeMergeReadingSource.read` in `backend/infrahub/core/schema_change/before_merge/protocols.py`. Rename the parameters `source_branch` and `destination_branch` of both, and the fields of the same names of `BeforeMergeReading` in `backend/infrahub/core/schema_change/before_merge/models.py`, to `branch` and `default_branch`, and update `record_builder.py`, `migration_counter.py`, `step_validator.py` and `runner.py` in the same directory. The reader gives the time to the plan builder, stores it as `calculated_at` and gives it to `merge_scopes`. Remove the `clock` of the reader, and its argument in `build_before_merge_reader` in `backend/infrahub/core/schema_change/factory.py`. `MergeSchemaGate.check` in `backend/infrahub/core/merge/schema_gate.py` passes `at=merge_at`. `backend/infrahub/core/schema_change/before_merge/runner.py` already passes the end time of its diff (needs T049)
- [ ] T051 Update the callers and the fakes in the tests, with no change to an assertion except the names of the two branches of a reading: `backend/tests/unit/core/merge/test_schema_plan_builder.py`, `backend/tests/unit/core/merge/helpers.py` (`FixedMergeSchemaPlanSource`, `FixedBeforeMergeReader`), `backend/tests/unit/core/schema_change/before_merge/test_reader.py`, `backend/tests/component/core/merge/test_schema_plan_builder.py`, `backend/tests/component/core/merge/test_merge_holds_the_graph_lock.py` (`RecordingPlanReader`), `backend/tests/component/core/merge/helpers.py`, and `test_runner.py` and `test_migration_counter.py` in `backend/tests/unit/core/schema_change/before_merge/`. In `backend/tests/unit/core/merge/test_schema_gate.py`, assert that the gate reads at the merge time. In `test_reader.py`, assert that the plan builder and the scope resolver receive the time of the reading
- [ ] T052 Run T047, the files of T051, `backend/tests/unit/core/schema_change/before_merge/test_runner.py`, `backend/tests/component/core/schema_change/before_merge/test_tasks.py` and `backend/tests/component/core/schema_change/before_merge/test_out_of_date_reader.py`, one Docker-backed session at a time. Then commit the work as the third commit of PR 2 when the owner asks for a commit

**Checkpoint**: The classes of the merge take a second implementation of each part that a rebase does
differently. A merge does what it did before, except for the two changes that the contract states:
the order of the writes of a refused merge, and the time of a reading.

---

## Phase 4: Documents and publication of PR 2

- [ ] T053 [P] Update `dev/knowledge/backend/schema-change-merge.md`: the order in which the gate creates the application, stores the pre-merge result and closes the application ("The checks before the first write" and "The before-merge result"), the classes that save and migrate a step ("The steps"), the classes of "The final check" and "The copies", the graph reverter and the state restorer ("When a merge fails"), and the time at which the plan is read. In the same pass, delete the repeated line `still close it.` in "The checks before the first write"
- [ ] T054 [P] Update `dev/knowledge/backend/schema-changes.md`: `target_branch` of an application in the list of records, in "Why the edges have no `branch` property" and in "Deleting a branch"; and the filter on the application type in the deletion that the checks of a merge run
- [ ] T055 [P] Search `dev/knowledge/backend/` for `merge_started`, `diff_merger.rollback`, `destination_schema_changed_at`, `StagedApplyStateReader`, `_store_result`, `_run_final_check` and `_save_and_migrate`, and correct each statement that PR 2 made wrong. Leave the two documents of T053 and T054 to those tasks. Check at least `merge-failure-recovery.md`, `schema-change-apply.md` and `merge-schema-checks.md`
- [ ] T056 [P] Search `docs/docs/branches/merge.mdx`, `docs/docs/proposed-changes/overview.mdx`, `docs/docs/schema/stage-a-schema-change.mdx` and `changelog/` for a query or a text that names `branch` of an application, and correct it. PR 2 gets no changelog fragment of its own when none is found, because the renamed field is not in a release and no other change is one that a user can notice
- [ ] T057 Confirm the benchmark coverage of the queries that PR 2 changes (`MergeApplicationQuery`, `MergeApplicationDeleteUnappliedQuery`, `SchemaChangeAppliedListQuery`) in `backend/tests/benchmark/intensive/test_merge_schema_changes.py`, which merges branches with schema changes. Extend it only when it does not reach one of them. State the result in the pull request description, and name the label `ci/run-intensive-benchmarks`, which that directory needs in CI
- [ ] T058 Run the tests that use the whole merge, one session at a time: `backend/tests/component/proposed_change/test_merge_refused_by_schema_changes.py`, `backend/tests/component/core/merge/test_recovery_rollback.py`, `backend/tests/component/core/merge/test_merge_of_changes_to_nodes_of_a_renamed_kind.py`, `backend/tests/functional/merge/test_merge_rename_refusals.py` and `backend/tests/functional/schema_change/test_rebase_then_merge_schema_changes.py`. Do not run the whole component suite, which CI runs
- [ ] T059 Prepare PR 2:
  - run `uv run invoke format`, `uv run invoke lint` and `uv run invoke docs.validate`;
  - check that the diff has at most 10,000 changed lines and holds no file of `dev/specs/ifc-3692-replay-migrations-on-rebase/` and no `test_local_ifc3692_*.py` file;
  - list in the description each assertion that changed and why, and the two changes of behaviour of the checkpoint of Phase 3;
  - write the description by `dev/guidelines/pull-requests.md`, and push and open the pull request only when the owner asks for it;
  - after it is open, run the `reviewing-pull-requests` skill on its URL.

---

## Dependencies & Execution Order

### Pull requests

- PR 1 (Phase 2) needs only the setup. It changes `core/query/node.py`,
  `core/migrations/query/attribute_rename.py` and `core/diff/enricher/labels.py`, which PR 2 does not
  change.
- PR 2 (Phases 3 and 4) needs only the setup, and can start before PR 1 is merged.
- PR 3 needs PR 2. PRs 4 and 5 follow PR 3. Their tasks are not in this file.

### User stories

- User Story 1 is not complete after these two pull requests. PR 1 delivers its FR-015, its FR-016
  and the diff update of its removed kind. The ordered steps of a rebase come with PR 4.
- User Story 2 (a failed rebase leaves the branch as it was) and User Story 3 (a branch open at the
  upgrade) have no task here.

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

# PR 2, documents
Task: "T053 schema-change-merge.md"
Task: "T054 schema-changes.md"
Task: "T056 the user documentation and the changelog"
```

Tests that start Neo4j run one session at a time, also when the tasks are done in parallel.

## Delivery strategy

1. First deliverable: PR 1. Each of its three fixes helps a schema owner without the rest of the
   work.
2. Second deliverable: PR 2, in three commits, so that a reviewer can read the commit that only
   moves code apart from the rename and from the change to the time of a reading.
3. Before PR 3: write the tasks of PRs 3 to 5 in this file.

## Notes

- Comments and docstrings hold one sentence on the reason, and name no ticket, no requirement ID and
  no other class or method (`dev/guidelines/code-doc-style.md`). Test names follow the same rule.
- No test asserts that code no longer calls a method. Each test asserts a result.

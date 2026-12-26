# Research: Ordered schema changes at rebase, with their records and a rollback

**Date**: 2026-12-22 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Each decision states what was chosen, why, and what else was considered. A statement about the
code names the module and the symbol that was read. A statement that no code or run supports is
marked "not verified".

The decisions R1 to R15 cover the design. The sections "Point 1" to "Point 10" answer the points
of the specification ("Points that the plan must settle"), in the same order.

## R1. What each direction means after the graph rebase

**Decision**: the plan has the two directions of a merge (FR-001), and every write of a step
goes to the rebased branch or to the global branch.

- The default branch's steps run migrations only, on the nodes that the branch created or
  changed. They write no schema: after the graph rebase the branch reads the default branch's
  schema at the rebase time for every element that the branch did not change.
- The branch's steps run their migrations on the nodes that the default branch and the global
  branch created after the old `branched_from`. A step of the branch also writes the schema
  differences that its operations cause (Point 3).
- The default branch's steps run first (specification, "Assumptions").

**Rationale**: the graph rebase keeps the branch's schema edges and moves their start time
(FR-005, `core/rebase/graph_rebaser.py::BranchGraphRebaser`). The stored schema of the branch after the
move is therefore the default branch's schema at the rebase time with the branch's own schema
edges on top. Only the data is in an older form: the branch's nodes hold the default branch's old
form, and the default branch's new nodes hold no change of the branch.

**Alternatives considered**: one chain of steps. FR-001 rejects it, because a node created on the
branch holds the branch's final names.

## R2. Reuse of the classes of the merge and of the pre-merge calculation

**Decision**: a rebase runs the classes of the merge. It has no second class for a part that a
merge has. Where a rebase differs, the class takes a value or a collaborator, the merge passes
the one that holds today's behaviour, and the rebase passes its own. The owner asked for this on
2026-12-22, and again in the review of the first version of these documents.
[contracts/internal-interfaces.md](contracts/internal-interfaces.md) states each change.

Used with no change:

- `core/schema_change/replay/planner.py::SchemaReplayPlanner`, its deciders and its step
  builder, with the selections of the branch's conflicts (R4).
- `core/schema_change/before_merge/step_validator.py::BeforeMergeStepValidator`,
  `core/schema_change/replay/validation_runner.py::StepValidationRunner` and
  `core/merge/constraints.py::MergeConstraintValidator` for FR-013.
- `core/migrations/schema/node_scope.py::BranchDiffNodesScope`, `CreatedNodesScope` and
  `MigrationScopeSelector`.
- `core/rollback.py::GraphRollbacker`, `core/merge/application_closer.py::MergeApplicationCloser`
  and `core/merge/schema_realigner.py::DestinationSchemaRealigner`.
- `services/protocols.py::WorkerLiveness` and the setting
  `main.merge_failure_grace_period_seconds`.

Used with a new value. The merge passes the value that keeps today's behaviour, except for the
time of a reading, which every caller now gives (R15):

- `core/schema_change/replay/renamed_field_detector.py::RenamedFieldChangeDetector`, with the sides
  whose rename refuses the operation (R4).
- `core/schema_change/before_merge/reader.py::BeforeMergeReader.read` and
  `core/merge/schema_plan_builder.py::MergeSchemaPlanBuilder.build`: the time of the reading, as
  a required argument (R15). The reader's staged schema change reader and scope resolver are
  collaborators already, and the rebase passes its own for each.
- `core/schema_change/merge_application_repository.py::MergeApplicationRepository`: the
  application type and the property that names the branch of the user (`source_branch` for a
  merge, `target_branch` for a rebase). Three places use them: the creation of an application,
  `MergeApplicationQuery` and `MergeApplicationDeleteUnappliedQuery`. The other queries of the
  repository select by the ID of an application or of a step, and do not change. No query is
  copied.
- `core/schema_change/replay/renamed_kind_node_detector.py::RenamedKindNodeChangeDetector`: the
  changes of the branch that count for a kind that the default branch renamed, as a set of
  change types (FR-004, R4).
- `core/schema_change/staging/apply_state.py::StagedApplyStateReader`: the lock namespace. The
  class decides from the time at which the work started, the grace period and the worker named
  in the token of a lock, which is the rule that a rebase needs (R8).
- `core/merge/schema_gate.py::MergeSchemaGate`: the advice that ends a refusal text (R3).

Used with a collaborator that has one implementation for the merge and one for the rebase. The
merge's implementation holds today's code, moved out of the class with no change:

- `MergeSchemaGate`: the recorder of the validation of the steps (R3).
- `core/schema_change/replay/step_runner.py::SchemaReplayStepRunner`: how a step that saves the
  schema runs. The merge's implementation builds a candidate from the registry schema and saves
  it, as `_save_and_migrate` does today. The rebase's writes the schema differences of the step
  (Point 3) and runs the migrations of the planned schemas. The code that runs migrations only
  (`_migrate`) moves to a class that the runner and the rebase's implementation both use.
- `core/merge/schema_step_applier.py::MergeSchemaStepApplier`: the final check and the
  completion. Its loop over the steps, the timestamps, the `operation_ats` and the error of a
  failed step are used as they are. The branch that the steps write to becomes a value of its
  own; today it is the destination branch of the merge.
- `core/merge/rollback_handler.py::MergeRollbackHandler`: the graph revert and the restore of the
  branch state. Its order, its locks, its realignment of the schema and its close of the
  application as rolled back or as failed are used as they are.

Rebase implementations of collaborators that exist already:

- `core/merge/conflict_gate.py::DataConflictGate`: the rule of FR-003 (R4).
- `core/schema_change/protocols.py::MergeApplicationStore`: the repository built for the type
  `rebase`.
- `core/schema_change/before_merge/protocols.py::MergeScopeResolver`: the two node sets of
  FR-006 (R5).
- `core/schema_change/protocols.py::StagedSchemaChangeReader`: one that returns nothing.
  `BeforeMergeReader.read` adds a refusal when the branch has a staged schema change, and a
  staged schema change does not refuse a rebase today.

What only a rebase has:

- The order of a rebase (the orchestrator). A merge blocks writes on two branches and runs the
  graph merge; a rebase moves the edges of one branch.
- The four passes over the edges of a branch (Point 8). They replace
  `core/query/branch.py::RebaseBranchQuery` for every rebase.
- The status and the two properties of the branch.
- The ender of a stopped rebase (R8).

Not reused: `core/schema_change/before_merge/requester.py::BeforeMergeResultRequester` and the
status `WAITING` of a calculation. They exist for a record that a request writes before a worker
starts. A rebase writes its first record in the worker (R6).

**Rationale**: a rebase and a merge run the same sequence: read a plan, refuse before any write,
record an application, run one step for each schema change, check the result, complete the
records, and roll back on a failure. They differ in which branch the steps write to, which nodes
each step covers, what the final check compares, what the completion writes and what the rollback
restores.

**Alternatives considered**:

- A second set of classes for the rebase. The first version of the plan had a plan builder, a
  gate and an application repository for the rebase; the application repository alone is about
  1,000 lines. The second version still had a step applier, a rollback handler and a state reader
  for the rebase, and moved the loop of the step applier to a third class. The owner's review
  asked why the class of the merge could not be used. Each can, with the collaborators above.
- Each change to a merge class in the pull request that adds the rebase's implementation, so
  that no collaborator has one implementation when it merges. The owner chose one pull request
  for the changes to the merge classes, before any rebase code (decision 13). It is reviewed
  alone, with the merge tests unchanged, and the work is released together.

## R3. The gate, the order of the refusals and the validation records

**Decision**: the rebase calls `core/merge/schema_gate.py::MergeSchemaGate.check`, with the
rebase time as `merge_at`. The order of the refusals is the merge's: a refused step or a rename
rule, then a conflict of the diff, then a failed step validation, then a violated data
constraint. The gate changes in three ways:

- It gives `merge_at` to the reader as the time of the reading (R15).
- The advice that ends a refusal text is a value of the gate. Today it is the constant
  `MERGE_REFUSED_BY_VALIDATIONS_ADVICE`, "Fix the objects that fail these validations, and merge
  again."
- One collaborator records the validation of the steps. The owner asked in review whether the
  merge could use one implementation of an interface for its pre-merge records and the rebase
  another for its records. It can:
  - Today `MergeSchemaGate._store_result` stores a failing validation in the pre-merge result of
    the branch, through four collaborators of the gate (`node_id_reader`, `migration_counter`,
    `record_builder`, `result_store`). That method and those four collaborators become the
    merge's implementation.
  - The rebase's implementation writes the validation records on the steps of the application
    (FR-007), for an accepted plan and for a refused one.
  - The gate calls the recorder after it created the application, because the rebase's
    implementation needs the IDs of the steps. A refused merge stores its result before its
    application is created today, and after it with this change. When the application cannot be
    created, the gate calls the recorder with no application, so the merge's result is stored as
    today.

The flow maps the errors of the gate (`MergeSchemaChangesRefusedError`, `MergeRefusedError`,
`MergeConflictsUnresolvedError`, `MergeConstraintsViolatedError`) to a `ValidationError` with the
text of the refusal, because `cli/db.py::trigger_rebase_branches` and the callers of
`BranchRebase` handle that type today.

**Rationale**: the sequence of the gate is what a rebase needs. Two facts of the code prevent a
call with no change: the advice names the merge, and the gate stores a failing validation in the
pre-merge result of the branch.

**Consequence**: the gate records an application for every refusal, the conflict of the diff
included (`MergeSchemaGate._refuse`). The specification said that a rebase refused for a conflict
records nothing, and now says that it records a refused application. [plan.md](plan.md) lists
this under "Decisions that the sources do not state".

**Alternatives considered**:

- A gate class for the rebase that calls the same collaborators. It repeats the sequence and
  `_refuse`.
- A second collaborator beside `result_store`, for which the merge passes an implementation that
  does nothing, and a `result_store` that stores nothing for the rebase. The second version of
  the plan had this. It leaves two interfaces for one job.
- A conflict check before the gate that records nothing. It keeps the earlier text of the
  specification and changes the order of the refusals for a rebase.

**Not verified**:

- The text of `MergeConstraintsViolatedError` and of `MERGE_DETAILS_NOT_SAVED_ADVICE`. The first
  task of PR 4 lists every text that the gate can raise and says which ones a rebase replaces.
- What the rebase's implementation records when the data constraints could not be validated and
  a step validation failed. The gate does not store the result in that case today.

## R4. The conflict rule and the rename rules

**Decision**:

- The rule of FR-003 moves from `core/rebase/conflict_checker.py::RebaseConflictChecker`
  (`_rebase_keeps_branch_side` and `_build_unrebasable_conflicts_message`) into `core/rebase/conflict_gate.py`, as an
  implementation of `DataConflictGate`. The texts do not change.
- The planner gets the selections of the branch's conflicts, as in a merge. A conflict that
  reaches the planner is resolved for the branch, because the conflict gate refuses every other
  state. The planner then leaves the default branch's operation out of its step and records why
  (decision 8 of the owner).
- FR-004, "the default branch renamed a kind, and the branch changed the peers of a node of that
  kind": `core/schema_change/kind_node_change_repository.py::KindNodeChangeRepository` gets a
  read of the nodes of a kind, on the default branch at `branched_from`, whose vertex has an open
  edge of the branch. `RenamedKindNodeChangeDetector` takes the edge types and statuses that count
  for such a kind. The merge passes the added attribute, which is its rule today. The rebase passes
  every edge type that a node vertex can hold.

**Rationale**: run 2 of the specification shows that the read that the merge's rule uses
(`get_nodes_given_an_attribute_on_branch`) returns no node for a changed peer.

**Why this case is refused for a rebase and accepted for a merge**: the owner noted in review
that the rule should be the same for both. The rule is the same: a change to a node of a renamed
kind is refused when nothing carries it to the new vertex of the node. What is carried differs.

- The kind rename moves a node to a new vertex, and the changes that the other side made stay on
  the old vertex (docstring of `RenamedKindNodeChangeDetector`).
- When the branch renamed the kind, a merge refuses the nodes that the default branch deleted,
  gave an attribute or gave a peer (`test_merge_is_refused_before_any_write` in
  `backend/tests/component/core/merge/test_merge_of_changes_to_nodes_of_a_renamed_kind.py`). A
  rebase refuses the same.
- When the default branch renamed the kind and the branch added a peer, the graph merge writes
  the branch's change on the node of the default branch, which is the new vertex. The case
  `branch_adds_a_peer_through_a_relationship_from_before_the_branch` of
  `test_merge_keeps_the_change`, in the same file, asserts that the default branch then reads the
  new kind with both peers. This test was read and not run for this plan.
- A rebase has no graph merge. The branch's relationship edges stay where they are, on the old
  vertex, and the branch reads the relationship as empty (run 2).

Carrying the branch's edges to the new vertex in a rebase would make the two accept the same
cases. The specification lists it as out of scope (owner, 2026-12-22).

**The default branch renamed a kind, and the branch deleted a node of that kind**: nothing carries
the deletion to the new vertex in a rebase, so the set of changes of the rebase also holds the
deletion. The merge does not count it, because the graph merge applies the deletion to the node.

- Local component tests show that the branch reads the node again after today's rebase, under the
  new name of the kind, with an empty name and no peer. The diff holds no conflict, so the conflict
  rule does not refuse the rebase. A merge after that rebase deletes the node on the default branch.
- A change of the namespace of the kind gives the same result.
- When the default branch changed `inherit_from` of the kind instead, the diff holds a conflict on the
  node, and the conflict rule refuses the rebase and the merge.
- `KindNodeChangesQuery` finds the node when it reads the `IS_PART_OF` edges of the branch whose status is
  deleted. A deleted node that had a peer also holds `IS_RELATED` edges of the branch, so the read of the
  changed peers returns it too. The refusal must count such a node once.

**An attribute that one side renamed while the other side changed its value** (owner, 2026-12-25):

- The default branch renamed it: the rebase refuses the branch whatever the selection, with the text
  of the merge. The text gives steps that work: set the value on the branch back to its value when the
  branch was created, rebase the branch, then set the value again under the new name. A local
  component test shows that setting the value back clears the refusal of `RenamedFieldChangeDetector`
  in a merge. The same steps in a rebase with steps are not verified (T125).
- The branch renamed it: `RenamedFieldChangeDetector` gives no refusal in a rebase, and the conflict
  rule decides. The merge keeps its refusal. The detector takes the sides whose rename refuses the
  operation, as a set of `ConflictSide`: the merge passes both, and the rebase passes the default
  branch only (T117).

**Order of the two checks**: a rename refusal comes before the conflict gate, as in a merge. An
attribute that the default branch renamed and the branch changed gives the rename refusal, which
names the element and both names. An attribute that the branch renamed and the default branch changed
is a conflict of the diff (run 1), and the conflict gate accepts or refuses it.

## R5. The node sets and the timestamps of the steps

**Decision**:

- Both node sets are described with the `branched_from` from before the graph rebase (FR-006):
  - `BranchDiffNodesScope(diff_branch=<branch>)` for the default branch's steps;
  - `CreatedNodesScope` for the default branch and the global branch, from the old
    `branched_from` to the rebase time, for the branch's steps.
- `BeforeMergeReader.read` returns both scopes (`default_on_branch_scope` and
  `branch_on_default_scope`) from its scope resolver. The rebase gives it a resolver that returns
  the two scopes above. `MergeSchemaStepApplier` asks its scope resolver for the scopes when it
  runs the steps, which is after the move. `RebaseScopeResolver` holds the `branched_from` from
  before the move, so both descriptions are the same before and after it, and each one gives the
  same node IDs (T093).
- Each step has a timestamp later than the rebase time and than the step before it. The
  `operation_ats` of a step are the rebase time and the timestamps of the steps before it, as in
  a merge.
- In a step of the branch, a relationship removal and a migration of branch-local or branch-agnostic
  data run on every node, as `MigrationScopeSelector` decides for a merge. In a step of the default
  branch, every migration runs on the nodes of the diff only. The owner decided one rule for both
  directions, but it is not in the code: it makes a loss of values worse
  ([IFC-3814](https://opsmill.atlassian.net/browse/IFC-3814)).

**Rationale**: the move changes `branched_from`, from which `MigrationNodeScopeResolver.merge_scopes`
builds the window of the created nodes. A set built from the new value holds no node.

**Verified**: `backend/tests/component/core/rebase/test_scope_resolver.py` reads both sets before the
move, after it, and after an update of the diff.

## R6. The application of a rebase

**Decision**:

- The worker writes the first record. The request of `BranchRebase` stores nothing (decision 1).
- The gate creates the application with the status `running` and its steps `waiting`, as a
  merge does. Its `target_branch` is the rebased branch, its `source_branch` the default branch
  (R14), its `at` the rebase time, and its `branched_from` the value before the rebase
  (`SchemaChangeApplication.branched_from` exists and is "set for a rebase only").
- A branch holds at most one application of a rebase (decision 4). The orchestrator removes the
  earlier one at step 2, after it ended a stopped rebase.
- The statuses are those of a merge: `running`, `applied`, `refused`, `rolled_back`, `failed`.
  `failed` is the status of a rollback that did not complete.

**Rationale for no `waiting` status**: `WAITING` was added to a calculation because its record
is written by the request, and a calculation that waited for a worker longer than the grace
period read as failed. The application of a rebase is written by the worker under its lock, so
no record exists while a request waits.

**Alternatives considered**: an application written by the request with a status `waiting`. It
adds a value to a GraphQL enum that the merge and the apply use, an application for a rebase
that ends with no step, and a rule for a request that no worker starts. Rejected by the owner.

## R7. The rollback

**Decision**: a failure after the first batch of the move runs
`core/merge/rollback_handler.py::MergeRollbackHandler` with the collaborators of the rebase. The
handler keeps its order: revert the graph, realign the stored schema hash and the registry schema
of the branch that the steps wrote to, close the application, restore the state of the branch.
Each part can run again after a stop.

The graph revert of the rebase, in order:

1. `GraphRollbacker` at the timestamp of each step that started, with the scope
   `RollbackScope.AT_TIMESTAMP`, on the branch and the global branch.
2. Restore the start time of each edge of the branch from the stored property, and remove the
   property, in batches. The pass selects the edges that hold the property, so it also restores
   a branch whose move stopped part way.
3. `GraphRollbacker` at the rebase time on the global branch only. The retirement of agnostic
   fields (`BranchedFromMover._retire_agnostic_fields_of_base_changes`, in
   `core/rebase/branched_from_mover.py`) ends edges of the
   global branch at the rebase time.

The restore of the state of the rebase: `branched_from`, then the status from
`status_before_rebase`, and the two properties cleared.

The rollback has nothing else to undo:

- The changes to the stored schema changes of the branch are written in the first closing
  transaction, after the last step (FR-008).
- The edges that the branch closed before the rebase are deleted after that transaction
  (Point 8). A rolled-back rebase therefore leaves the branch as it was, these edges included.

**Rationale for the order**: see Point 1. The rebase time is never given to `GraphRollbacker`
for the branch, because every moved edge of the branch starts at the rebase time.

**A rollback that fails**: `MergeRollbackHandler` closes the application as `failed` and returns
false. The branch stays `NEED_REBASE` and `rebase_started_at` stays set, so the next rebase or
the watcher runs the rollback again.

**Not verified**: that `GraphRollbacker` accepts a target that is a branch other than the
default branch with the global branch beside it. `core/query/rollback.py` covers "the target
branch and the global branch", and the staged apply uses it for a branch
(`core/schema_change/staging/apply_recoverer.py::StagedApplyRecoverer`).

**Not known**: where the end of a stopped rebase reads the `schema_changed_at` of the branch from
before the rebase, which the handler needs to realign the stored schema hash
(`PreMergeState.target_schema_changed_at`). The orchestrator of PR 3 holds it in memory. A merge
stores it on the source branch (`pre_merge_destination_schema_changed_at`), and a rebase stores
only `rebase_started_at` and `status_before_rebase`. PR 4 tests whether a step changes
`schema_changed_at` of the rebased branch in the database, then the owner decides.

## R8. A rebase that runs, a rebase that stopped, and what ends it

**Decision**:

- The rebase lock comes from the lock registry, in a namespace of its own, with the branch name
  as its name. It has no expiry, and its token names the worker, as the apply lock does.
- `rebase_started_at` is written by the worker after it took the lock, and cleared in the
  transaction that ends the rebase.
- `core/schema_change/staging/apply_state.py::StagedApplyStateReader` reads the state, built
  with the lock namespace of the rebase and called with `rebase_started_at`:
  - `rebase_started_at` is null: no rebase (`NONE`);
  - the grace period since `rebase_started_at` has not passed, or an active worker holds the
    lock: the rebase runs (`RUNNING`);
  - the holder of the lock is not an active worker: the rebase stopped (`STOPPED`);
  - the lock is absent: the rebase stopped (`STOPPED_WITHOUT_LOCK`). A rebase that ends on an
    error that its rollback did not handle releases its lock and reads this way.
- The next rebase and the watcher end a rebase in either stopped state.
- A request that no worker has started has written nothing. It reads neither running nor
  stopped.
- The upgrade command rebases branches in its own process. It reads the active workers from their
  heartbeats in the cache, with a grace period of 0, because a rebase holds its start time only while
  it holds the rebase lock. The command writes a heartbeat too, so that a running worker does not read
  its rebases as stopped.
- What ends a stopped rebase depends on the application of that rebase:
  - `running` or `failed`: the rollback of R7;
  - `applied`: the deletion of the closed edges and the removal of the stored start times, then
    the second closing transaction. A branch whose status before the rebase was
    `NEED_UPGRADE_REBASE` keeps that status, because the end of a stopped rebase runs no graph
    migration (FR-009);
  - no application, and the `branched_from` of the branch is earlier than
    `rebase_started_at`: the stored start times are restored, the status is restored and the two
    properties are cleared. The rebase stopped before its gate, or it had no step and stopped
    during its move;
  - no application, and the `branched_from` of the branch is at or after `rebase_started_at`: the
    rebase had no step and stopped after its move. It is finished as an `applied` one is, with
    `branched_from` as the rebase time.
- Two rules make the comparison of the two times correct:
  - A rebase is refused when its start time is not later than the `branched_from` of the branch.
  - The rebase time is the end time of the diff, and is never earlier than `rebase_started_at`. The
    worker requests the diff after it wrote `rebase_started_at`. When an update of the diff was
    already in progress, that request can return a diff that ends before the rebase started. The
    worker then requests the diff once more, and refuses the rebase when the second diff also ends
    before the rebase started.
- A stopped rebase is ended by the next rebase of the branch, and by the merge watcher
  (decision 2). `tasks/merge_watcher.py` runs each minute. It also reads the
  branches whose `rebase_started_at` is set and submits one task for each stopped rebase.

**Rationale**: `StagedApplyStateReader.read` holds this rule already, with the lock namespace
of the staged apply written in the class.
`core/merge/failure_identifier.py::MergeFailureIdentifier.should_mark_as_failed_merge` applies
the same rule to a merge. The grace period covers a late worker heartbeat. It starts when the worker writes `rebase_started_at`, so
the wait for a worker never counts. This is the fault that the status `WAITING` removed from the
pre-merge calculation.

**Which application belongs to the stopped rebase**: a branch holds at most one application of a
rebase, and step 2 removes the earlier one before a rebase writes anything. An application that
exists while `rebase_started_at` is set is therefore the one of that rebase, unless the rebase
stopped before step 2 removed it. The reader compares the creation time of the application with
`rebase_started_at` and ignores an older one.

**Difference from a merge**: the watcher only marks a merge as `MERGE_FAILED`, and an
administrator runs `infrahub recover`. For a rebase, FR-009 already makes the rollback automatic
at the next rebase, so the watcher runs the same code.

**Alternatives considered**: a lock with an expiry that the worker renews, as the pre-merge
calculation has. If a renewal fails while the rebase runs, the rebase reads as stopped, and the
watcher would roll back a rebase that still writes.

## R9. The write block during a rebase

**Decision**: the status `NEED_REBASE` and the refresh of the branches (FR-009). No cache key
(decision 3). A write is refused with the error type of `NEED_REBASE` and a text that names the
rebase, because the text of `NEED_REBASE` tells the user to rebase the branch. A merge of the branch
is refused too, because a merge copies the stored start times (Point 7).

**A branch object that was read before the rebase**: a save of the whole object would replace the
status and the two properties of the rebase. `Branch.update` therefore never writes the two properties,
and does not write the status while the database holds `rebase_started_at`.

**What the refresh does on another worker**: `tasks/registry.py::update_branch_registry` reloads
the schema of a branch only when its stored schema hash changed. With an unchanged hash it
replaces the cached branch. The rebase keeps the stored hash unchanged until its second closing
transaction, so the first refresh and each periodic refresh during the rebase change only the
cached status and `branched_from`.

**Known limits**:

- An API worker that has not handled the refresh accepts a write on the branch. A write later
  than the rebase time is not in the diff, so the default branch's steps do not migrate its
  node.
- Between the move and the second closing transaction, a read of the branch can return data
  that a step has not migrated yet, and each worker reads it with the schema from before the
  rebase. A merge has the same period on the default branch.
- While the batches of the move run, a part of the branch's edges starts at the rebase time and
  the rest at their earlier time. A read that chooses the latest of two edges of the branch can
  choose the wrong one in that period. Today's rebase moves the edges in one transaction, so no
  read sees that state today.

## R10. The GraphQL read

**Decision**: `InfrahubSchemaChangeRebaseApplication(branch: String!)` returns the latest rebase
application of a branch, or null, with the type `InfrahubSchemaChangeApplication`. It has the
form and the reader of `graphql/queries/schema_change.py::InfrahubSchemaChangeMergeApplication`
(`graphql/resolvers/schema_change.py::get_latest_merge_application_node`). See
[contracts/schema-change-rebase.graphql](contracts/schema-change-rebase.graphql).

**Rationale**: `InfrahubSchemaChange` lists the schema changes of the branch of the request, and
an application is reached only through the steps of one of them. A branch with no schema change
of its own would have no read of its rebase.

**Also changed**: the description of the type `rebase` of `SchemaChangeApplicationType`, which
reads "No application has this type yet.", and the descriptions of `at` and `final_validations`
of `InfrahubSchemaChangeApplication`, which name the load, the merge and the apply.

## R11. A merge after a rebase does not read the application of the rebase

**Decision**: no change to the plan of a merge.

**What was read**: `core/schema_change/queries/applied.py::SchemaChangeAppliedListQuery` selects
the schema changes of a branch by the `branch` and `applied_at` of the schema change. It reads no
application and no step. After a rebase, `branched_from` is the rebase time, so the range of the
default branch for a merge ("applied after `branched_from`") holds no schema change that the
rebase applied.

**Not verified**: the other reads of a merge that reach an application or a step, which are the
copies on the default branch, the deletion of unapplied applications and the version read.
`MergeApplicationDeleteUnappliedQuery` matches on `source_branch`. A rebase application holds
the default branch there (R14), and no merge has the default branch as its source, so the query
of a merge does not match it. PR 4 holds a test: a rebase with steps, then a merge, and the plan of the merge
has no step for a schema change that the rebase applied.

## R12. The rebase of a branch that was open at the upgrade

**Decision**: the upgrade rebase (FR-010) is the last pull request and builds on the steps of
the others.

- `core/schema_change/difference_builder.py::SchemaDifferenceOperationBuilder` builds the schema
  changes that are not stored, before the rebase, as
  `core/schema_change/rebase_updater.py::RebaseSchemaChangeUpdater._replace_schema_changes` does
  today for the branch.
- The schema changes built for the default branch are created with the application and linked to
  it by a new edge. They hold no `branch` property, so no read by branch returns them, and they
  are deleted with the application.
- The schema changes built for the branch become applied schema changes of the branch with the
  source `upgrade` in the first closing transaction, where they replace the loads of the branch.
- The order of the steps is that of FR-010.

**Not verified**: how the planner takes steps that come from four lists instead of two. The
first task of PR 5 reads `SchemaReplayPlanner.plan_direction` for this.

**Not known**: what the upgrade rebase builds for a branch that keeps `NEED_UPGRADE_REBASE` after
the end of a stopped rebase finished it (R8). The `branched_from` of that branch is later than the
upgrade, its schema changes with the source `upgrade` can already be stored, and the next rebase
removes the application that owns the schema changes built for the default branch. The first task
of PR 5 records it.

## R13. Test levels

**Decision**:

- Unit: the state reader with the lock namespace of the rebase; the order of the orchestrator
  with recording collaborators; the conflict gate on conflicts that the test builds.
- Component, against Neo4j: the four passes in batches; a failure at each step position, with the
  steps of a real plan (SC-003); each refusal (SC-006); each node row
  of FR-006 for each migration type (SC-004); the records and the deletion of a branch (SC-007);
  a stop at each point between the first batch of the move and the second closing transaction, then the
  next rebase and the watcher.
- Functional: the refusals of `BranchRebase` and `BranchDelete`, and the new query.
- Integration, with the full stack: a rebase with steps, a rebase that rolls back, and a rebase
  followed by a merge (SC-005).

The merge tests of each class of the merge that changes must pass with no change to their
assertions, except the two kinds that PR 2 of [plan.md](plan.md) names.

The local tests of the five runs of the specification are the starting point for the component
tests of PR 1 and PR 4. They are not committed as they are: they print observations, and
several seed data with their own Cypher.

## R14. The two branches of an application, and the index

**Decision** (decision 10 of the owner): an application holds `source_branch` and
`target_branch`. The property `branch` of `SchemaChangeApplication` is renamed to
`target_branch`, in the graph, in the model and in the GraphQL type. A new index covers
`SchemaChangeApplication(target_branch)`.

Values for each type:

- load and apply: `target_branch` is the branch of the load or the apply; `source_branch` is
  null. The schema changes do not cross from one branch to another.
- merge: `source_branch` is the merged branch; `target_branch` is the default branch. As today.
- rebase: `source_branch` is the default branch; `target_branch` is the rebased branch.

**What the owner said, and what the plan added**: the owner proposed the two names, so that a
reader can tell whether the schema changes cross a branch and in which direction. The plan
proposed the value of `source_branch` for a rebase, and the owner confirmed it on 2026-12-23. The steps of a merge and of a rebase
run in both directions, and `SchemaChangeStep.direction` holds the direction of each step.

**What was read**:

- `graphql/types/schema_change.py`: `branch` reads "Branch that the schema changes were applied
  to. For a merge: the default branch.", and `source_branch` reads "Branch that was merged. Null
  for a load, a rebase and an apply."
- The type `InfrahubSchemaChangeApplication` is in `schema/schema.graphql` on `develop` and not on
  `stable` (2026-12-22). No file of `frontend/app/src` outside the generated types names
  `InfrahubSchemaChange`. The rename therefore changes no released field and no front end query.
- Every schema load, merge, apply and rebase creates one `SchemaChangeApplication`. The
  applications of the default branch are never deleted, so their number grows for the life of a
  deployment.
- The reads of a rebase select the application whose `target_branch` is the rebased branch and
  whose type is `rebase`: at the start of each rebase, in the ender of a stopped rebase, in the
  deletion of a branch and in the new query. That property has no index today. The same read of
  a merge selects by `source_branch`, which has one
  (`schema_change_application_source_branch`).
- A new index needs no graph migration (`dev/knowledge/backend/database-indexes.md`).

**Rules that follow**:

- The loads of a branch hold the same `target_branch` as its rebase application. Each read and
  each deletion of a rebase application also filters on the application type.
- The two queries that select by `source_branch` alone (`MergeApplicationDeleteUnappliedQuery`
  and the second part of `SchemaChangeDeleteByBranchQuery`) are called with the branch of the
  user, never with the default branch, so they do not match a rebase application.

**Not measured**: the time of the read without the index. The number of applications in a
deployment is not known.

**Alternatives considered**:

- Keep `branch` and leave `source_branch` null for a rebase, as the first version of the plan
  had. A reader then infers the direction from the type.
- Store the rebased branch in `source_branch`, and add no index. The field would hold the
  target of a rebase.

**Not verified**: the number of places that read the property. A search of
`core/schema_change/` and of the GraphQL type and resolvers on 2026-12-22 found about 50 lines
that name the branch of an application. The rename is a commit of its own in PR 2.

## R15. The time of a reading

**Decision** (owner's review, 2026-12-22): every reading of a plan takes a time, as a required
argument. `BeforeMergeReader.read` and `MergeSchemaPlanBuilder.build` have no reading "at the
current time".

- The gate gives its `merge_at`: the merge time for a merge, the rebase time for a rebase.
- The pre-merge calculation gives the end time of its diff, which it gives to the reader today.
- The plan builder reads the schema changes of each branch applied at or before that time, and
  the schema of each branch at that time.

**What the owner said**: a distinct timestamp makes sure that a merge, a rebase or an apply does
not include data that was not validated. Writes to the branches of the operation are blocked
during it, and the block is not complete.

**What was read**: `MergeSchemaGate.check` receives `merge_at` and calls the reader with no
time. `BeforeMergeReader.read` uses the current time when it gets none, and calls
`MergeSchemaPlanBuilder.build` with no time. `build` reads every schema change applied after
`branched_from` and the current schema of each branch (`current_schemas.read_schema`).

**Proposed read of the schema at a time**: the current schema when no schema change of the
branch was applied after the time, and `schema_reader.load_schema` at the time otherwise. The
builder reads the applied schema changes of both branches already, so it can tell the two cases
apart. In the common case a reading costs what it costs today.

**Effect on a merge and on a pre-merge calculation**: when a schema change is applied on one of
the two branches between the time and the read, their plan no longer holds it. With no such
schema change they read what they read today.

**Alternatives considered**: an optional time, with the current state when it is not given. The
second version of the plan had this, and only the rebase gave a time.

**Not verified**:

- That `current_schemas.read_schema` returns the stored schema of a branch at the current time.
- The tests of the merge and of the pre-merge calculation that depend on a reading with no time.
  A commit of its own in PR 2 makes the time required, and those tests must pass with no
  change to their assertions.

## Point 1. The rollback deletes the writes of the steps before it restores the start times

**Decision**: the graph revert of R7 deletes by timestamp what the steps wrote (pass 1) before it
restores the start times (pass 2), and the rebase time is never a timestamp of the branch for
`GraphRollbacker`.

**Rationale**:

- After the graph rebase every moved edge of the branch starts at the rebase time. A deletion of
  the edges that start at the rebase time would delete the data of the branch. The steps write at
  their own timestamps, which are later than the rebase time, so pass 1 deletes only what the
  steps wrote.
- A migration can create an edge with a copy of the properties of an edge that the rebase moved,
  `rebase_previous_from` included. `AttributeKindUpdateMigration`
  (`core/migrations/schema/attribute_kind_update.py`) and `core/migrations/query/attribute_rename.py`
  do this. The new edge starts at the timestamp of its step and holds the start time of the other
  edge. If the start times were restored first, the new edge would get that earlier time, and the
  deletion by timestamp would not find it.

**Not verified**: no test runs a rollback after a migration that copies these properties (T094).

## Point 2. How a running rebase is told apart from a stopped one

**Decision**: R8.

## Point 3. How a step limits the schema differences that it writes

**Decision**: for each schema path that the step's operations change, and for each path that an
operation left out of the step names, the step writes the value of the plan where the stored
schema of the branch holds another value. It keeps the IDs of the stored elements. A step with no
such difference writes no schema.

- The paths of a step come from the difference between the planned origin schema and the planned
  candidate of the step (`PlannedStep.origin_schema` and `PlannedStep.candidate`), which includes
  the derived values such as a `human_friendly_id` that names a renamed field, and from
  `PlannedStep.left_out`.
- The writer copies the stored schema of the branch, sets those paths to the planned values,
  calculates the difference with the stored schema and saves it at the timestamp of the step,
  through the schema manager.
- After the last step the rebase reads the stored schema with validation and compares it with
  the final schema of the plan (step 8 of the plan).

**Rationale**: FR-005 says that the branch keeps its stored schema and that no schema change of
the branch is removed and created again. Saving the planned candidate of each step, as a merge
does on the default branch, would write every element that differs between the plan and the
stored schema, the IDs included.

**Not verified**: that a comparison of schemas reports a difference for an element whose only
difference is its ID. The writer must ignore IDs. The first task of PR 4 tests acceptance
scenario 3 of User Story 1: a branch with schema changes and a default branch with none keeps an
identical stored schema, the IDs included.

## Point 4. The read of the stored schema between the move and the last step

**Decision**: the schema difference writer reads the stored schema of the branch without
processing it. `core/schema/manager.py::SchemaManager.load_schema_from_db` gets an option for
this. The validated read happens once, after the last step.

**Rationale**: run 3 shows that the read with validation fails when a path of the branch's
schema names a field that the default branch renamed, and that the read with validation turned
off still fails for `human_friendly_id` and `uniqueness_constraints`. `load_schema_from_db` has
the argument `validate_schema` and processes the schema in both cases. The registry of each
worker keeps the schema from before the rebase until the stored hash changes (R9), so no other
read of the stored schema happens in that period.

**Alternatives considered**: rewrite the paths before the first read. The rewrite is the write of
a step of the branch, which needs the read.

**Not verified**: that the read without processing returns the stored value of each path for the
five properties of run 3. The first task of PR 4 tests it on the branches of run 3.

## Point 5. The edges that stay open on a vertex that a migration replaced or removed

**Decision**: the rebase does not close them, because the accepted cases do not leave one.

- A rename by the default branch of an attribute whose value the branch changed, and of a kind whose
  peer the branch changed: refused by FR-004 (R4).
- Kind removed: refused by the conflict rule (Point 6).
- Attribute removed with a changed value: refused by the conflict rule. Run 5 of the
  specification, made for this plan on 2026-12-22, shows that the diff holds a conflict in which
  the default branch's side is a removal, and that today's rebase refuses it with or without a
  selection for the branch.

**Not verified**: the two profile cases of run 2. PR 4 holds a test for each. If the conflict
rule accepts one, a second test merges the branch after the rebase, and the result decides
whether a step must close the edge.

## Point 6. The diff update after the default branch removed a kind that has relationships

**Decision**: `core/diff/enricher/labels.py::DiffLabelsEnricher` (`_update_relationship_labels`)
gives a relationship no label when the schema of the diff branch does not hold the kind of the
node. The rebase and the merge of such a branch are then refused for the conflict on the node, as
they are today for a kind with no relationship.

**Rationale**: the second part of run 2 shows the error `SchemaNotFoundError` in the step that
sets the labels of the relationships. That step reads the kind of each node in a schema, with no
check that the schema holds the kind.

**Tests**: the local test `backend/tests/component/core/merge/test_local_ifc3692_removed_kind.py`
has the four cases (rebase and merge, with and without a relationship).

## Point 7. The removal of the stored start times runs in batches

**Decision**: the branch stays `NEED_REBASE` until the deletion of the closed edges and the
removal pass have ended, and `rebase_started_at` stays set. A rebase that stopped during either
pass reads: application `applied`, `rebase_started_at` set. Whatever ends it runs both passes
again and sets `OPEN` (R8). Each pass selects what is left, so running it again is safe. A rebase
that stopped during its move or its steps reads: application `running`.

**Rationale**:

- The status of the application tells the two apart, so no edge needs to be inspected.
- `core/diff/query/bulk_merge.py` copies every property of a branch edge to the default branch
  (`SET new_edge = properties(src)`, six statements). A stored start time on an `OPEN` branch
  would be copied by the next merge. A branch that is `NEED_REBASE` accepts no write and no
  merge.

**Alternatives considered**: set `OPEN` in the transaction that closes the application, then
remove the stored start times. The first version of the plan had this order. The branch is
writable sooner, and a merge can copy the property.

## Point 8. The memory limit of the passes over the edges of a branch

**Decision** (decision 9 of the owner): every rebase runs the same four passes over the edges of
the branch, whether it has steps or not. Each pass runs in batches of 10,000 edges, and each
batch commits on its own, so none has a limit from the memory of one transaction.

- The move: for each edge of the branch that is open at the rebase time, starts before it and holds
  no stored start time, store the start time and set it to the rebase time.
- The restore, in a rollback: for each edge that holds a stored start time, set the start time
  back and remove the property.
- The deletion, after the last write that can be undone: delete each edge that the branch closed
  before the rebase time, and each vertex that this leaves with no edge.
- The removal, after the deletion: remove the stored start time.

`branched_from` moves in one transaction after the last batch of the move, with the retirement of
the agnostic fields. `core/query/branch.py::RebaseBranchQuery` is no longer used.

**The form of a batch**: one statement with `CALL … IN TRANSACTIONS OF $batch_size ROWS` in an
auto-commit transaction, as `MergeApplicationDeleteUnappliedQuery` has it. At 2,000,000 edges, a
statement with `LIMIT` that the caller runs until it changes no edge took about four times as long.
[plan.md](plan.md), "PR 3", gives the times of the passes at the sizes of run 4.

**Rationale**:

- The owner noted in review that the move could be too large for one transaction, and then that
  one path for every rebase is easier than a path chosen by whether schema changes exist. Run 4
  shows that today's graph rebase fails at 400,000 edges in the test container, and that a pass
  in batches works at 2,000,000 edges where one transaction fails.
- The first version of this plan kept the move in one transaction, because a branch whose edges
  are partly moved can be read wrongly (R9). That holds only until the move ends or is restored,
  the branch accepts no write in that period, and a read between the move and the last step is
  already limited (R9).
- A stop between two batches leaves a state that the restore pass handles: the stored property
  says which edges were moved.
- `RebaseBranchQuery` deletes the closed edges in the transaction that moves the others. In
  batches, a deletion before the steps could not be undone by a rollback, so it runs after the
  last write that can be undone. Until then these edges are closed, so no read at the current
  time returns them.

**Why a rebase with no step also stores the start times**: its move can stop between two
batches. It has no application, so nothing holds its rebase time, and a stopped move cannot be
continued. The stored start times restore it (R8).

**Cost for a rebase with no schema change**: it writes and removes one property on each edge of
the branch, which today's rebase does not. Run 4 measured both in one transaction: the move that
stores start times took 25% to 30% longer than today's graph rebase, and the removal 53% to 61%
of today's graph rebase. SC-008 said that such a rebase takes no longer than today, and is
changed.

**Alternatives considered**:

- One transaction for the move, as the first version had. It keeps the limit of run 4.
- Batches only for a rebase that has steps, and today's transaction otherwise. The second version
  had this. Rejected by the owner.
- No stored start time for a rebase with no step, and a third property on the branch that holds
  the rebase time, so that a stopped move continues. It saves the removal pass for the most
  common rebase, and adds a property and a second way to end a stopped rebase.
- The deletion of the closed edges in batches before the move. A rolled-back rebase then leaves
  the branch without them, as the specification said before this plan. It is the fallback if the
  steps cannot run while these edges exist.

**Not verified**:

- That the steps run correctly while the branch holds closed edges whose start time is earlier
  than the new `branched_from`. A schema load on a branch runs the same migrations on a branch
  that holds closed edges, but there their start time is later than `branched_from`. PR 4
  starts with a test of a branch that changed one value twice.

## Point 9. Whether FR-015 also changes the choice of the edge between the node and the attribute

**Decision**: yes. Both orders of `core/query/node.py::NodeListGetAttributeQuery` get the status
as their third key, which is the order of Constitution II.

**Rationale**: the neighbouring reads use the full order. Run 1 shows the fault for the value
edge. No write is known that gives a node two edges to one attribute with the same branch level
and start time, so the change for that edge has no test of a fault; it has a test that the read
still returns the same rows.

## Point 10. The existing parts that the brief names for reuse

**Decision**: R2 lists each one. `KindReferenceDecider` and the other deciders are used through
`SchemaReplayPlanner`, with no change.

## Runs and reads made for this plan

- Run 5 of the specification: today's rebase after the default branch removed an attribute that
  the branch changed (2026-12-22, on `develop`).
- Code read on 2026-12-22, on `develop` at the commit of
  [IFC-3693](https://opsmill.atlassian.net/browse/IFC-3693): the modules named in R2, R3, R7, R8,
  R9, R10, R11 and R14.
- The four passes in batches at the sizes of run 4, with the graph rebase in one transaction beside
  them (2026-12-23, Point 8).
- Which migrations write schema vertices, and what they do on the stored schema of a rebased branch
  (T091, 2026-12-25, code of PR 3 and T090, testcontainers Neo4j):
  - Of the six modules, a step reaches only `node_kind_update.py`, through `node_duplicate.py`.
    Graph migrations of an upgrade use the others: `schema_attribute_update.py` and
    `relationship_duplicate.py` (m012), `delete_element_in_schema.py` (m012, m013),
    `bulk_rewrite_schema_attribute.py` (m073). `node_duplicate.py` selects the vertices of the
    changed kind only, and a user cannot change a kind of the namespace `Schema`.
  - A step whose schema change changes kinds of the user leaves the stored schema of the branch as it
    was: `test_steps_with_closed_edges.py` compares its hash before and after 12 migration types.
  - A step of the core schema update can hold a migration of the kinds `SchemaNode`, `SchemaGeneric`,
    `SchemaAttribute` or `SchemaRelationship`, for example `node.attribute.add` for a property that a
    version adds to them. None of the six modules names this case. Run on every node, as today's rebase
    does, the migration adds the attribute to the schema vertices that the branch created. With
    `BranchDiffNodesScope` (R5) it does not, because that scope leaves out the schema kinds. A later
    load on the branch that sets the property of such a kind then raises nothing, and the stored
    schema does not hold the value.
  - The local file `backend/tests/component/core/rebase/test_local_ifc3692_schema_vertices.py`
    holds these runs, with a run of today's whole rebase after a core schema update.

Runs that the plan listed and that were not made. Each is the first task of a pull request:

- The stored schema read without processing (Point 4, PR 4).
- The texts that the gate can raise (R3, PR 4).
- A rebase with steps followed by a merge (R11, PR 4).
- The steps on a branch that still holds the edges that it closed before the rebase (Point 8,
  PR 4).

# Internal interfaces: Ordered schema changes at rebase

**Date**: 2026-12-22, revised after the owner's review of the same day | **Plan**:
[../plan.md](../plan.md) | **Research**: [../research.md](../research.md) | **Data model**:
[../data-model.md](../data-model.md)

A rebase and a merge run the same sequence: read a plan, refuse before any write, record an
application, run one step for each schema change, check the result, complete the records, and roll
back on a failure. This document keeps one class for each part of that sequence. Where a rebase
and a merge differ, the class takes a collaborator, and the merge and the rebase each pass their
own.

A signature is a proposal for the tasks; the names of new classes and methods can change in
review. Existing symbols are named as they are in the code.

Rules that every component follows (`dev/guidelines/backend/component-design.md`):

- collaborators come through `__init__` as required parameters;
- the factory builds the whole graph of components before the work starts, and resolves the
  settings and the lock registry there;
- a step that some callers skip is an implementation that does nothing, not `None`;
- persistence is behind a repository and `Query` classes that return a typed result.

Rule of the owner for this work (2026-12-22): the name of a Boolean argument or attribute starts
with a verb, such as `is_`, `has_`, `do_` or `add_`, so that a call shows that the value is a
Boolean. This document adds one Boolean, `has_started` on the graph reverter. Where a merge and
a rebase differ, a class takes an implementation or a set of values, not a Boolean.

## Classes that the merge and the rebase share

For each class: what it does today, what differs for a rebase, and the collaborator or value that
carries the difference. The merge passes the collaborator that holds today's behaviour, moved out
of the class with no change. The merge tests keep their assertions, except those on the order of
the writes of a refused merge (`MergeSchemaGate`) and on the
names of the renamed fields.

### The two branches of an operation

A merge class uses `source_branch` and `destination_branch` today for two things that are the same
in a merge and differ in a rebase (owner, 2026-12-23):

- the direction: the branch whose changes the operation brings in, and the branch that it writes;
- the role: the branch of the user, which has a `branched_from` and a diff, and the default branch.

One value holds both. It is a new file, `core/merge/operation_branches.py`:

```python
@dataclass(frozen=True)
class OperationBranches:
    source: Branch    # the branch whose changes the operation brings in
    target: Branch    # the branch that the operation writes

    # raises ValueError unless exactly one of the two is the default branch (`Branch.is_default`)
    @property
    def user_branch(self) -> Branch: ...
    @property
    def default_branch(self) -> Branch: ...
```

- A merge builds it with the branch of the user as `source` and the default branch as `target`. A
  rebase builds it the other way round. The two roles are the same for both.
- The gate and the step applier take it. They use `source` and `target` to store and to write, and
  the roles to read.
- A class that only writes takes the target branch. A class that only reads takes `branch` (the
  branch of the user) and `default_branch`, and needs no direction: a merge and a rebase plan the
  same steps, in both directions of `SchemaChangeStep.direction`.
- `is_default` is read in this class only.
- A merge of the default branch into itself raises a `ValidationError` today. The builder of the
  merge raises the same error before it builds the value.

### `core/schema_change/replay/planner.py::SchemaReplayPlanner`

No change. The rebase calls `plan` with the same inputs as a merge, and the steps of the branch
are marked as saving the schema for both.

### `core/schema_change/before_merge/reader.py::BeforeMergeReader`

- **The time of the reading.** `read(branch, default_branch, at)`: `at` becomes a
  required argument, and the reader gives it to its plan builder. Today `at` is optional, the
  reader uses the current time without it, and the plan builder gets no time.
- **The names of the branches.** `source_branch` and `destination_branch` become `branch` and
  `default_branch`, in the reader and in `BeforeMergeReading`, because the reader starts from the
  branch of the user for both operations.
- **A staged schema change.** The reader adds a refusal when the branch has one. The rebase gives
  it an implementation of `core/schema_change/protocols.py::StagedSchemaChangeReader` that returns
  nothing.
- **The node sets.** The rebase gives it an implementation of
  `core/schema_change/before_merge/protocols.py::MergeScopeResolver` that returns the two sets of
  FR-006.

### `core/merge/schema_plan_builder.py::MergeSchemaPlanBuilder`

`build(branch, default_branch, at)`: `at` is a new required argument, and the two branches are
renamed as in the reader. The protocol
`core/schema_change/protocols.py::MergeSchemaPlanSource` gets it as well.

The owner's rule (2026-12-22): a merge, a rebase and an apply each read at a stated time, so that
none includes data that was not validated. A write to a branch during the operation is blocked,
but the block is not complete.

- Every caller gives its time: the gate gives the merge time or the rebase time, and the
  pre-merge calculation gives the end time of its diff.
- The builder reads the schema changes of each branch that were applied at or before `at`. Today
  it reads every schema change applied after `branched_from`.
- The builder reads the schema of each branch at `at`. Proposed: the current schema
  (`current_schemas.read_schema`, as today) when no schema change of that branch was applied
  after `at`, and the stored schema at `at` (`schema_reader.load_schema`, which the builder
  already uses for the schema at `branched_from`) otherwise.
- This changes what a merge and a pre-merge calculation read when a schema change is applied
  between their time and the read. With no such schema change they read what they read today.

### `core/merge/schema_gate.py::MergeSchemaGate`

The sequence of `check` does not change. The rebase calls it with the rebase time as `merge_at`.

- The gate takes `OperationBranches`. It gives the two roles to the reader and the branch of the
  user to the conflict gate (`DataConflictGate.check(branch)`), and it creates the application with
  `source` and `target`.
- `check` gives `merge_at` to the reader as the time of the reading. Today it gives no time.
- `conflict_gate` (exists, `core/merge/conflict_gate.py::DataConflictGate`): the rebase passes the
  rule of FR-003.
- `records` (exists, `MergeApplicationStore`): the rebase passes the repository built for the
  type `rebase`.
- New value: the advice that ends a refusal by validations. Today it is the constant
  `MERGE_REFUSED_BY_VALIDATIONS_ADVICE`. `build_refusal_text` takes it as an argument.
- One collaborator records the validation of the steps, with one implementation for the merge
  and one for the rebase (owner's review, 2026-12-22):

  ```python
  class GateValidationRecorder(Protocol):
      async def record(self, *, reading: BeforeMergeReading, validation: BeforeMergeValidation,
                       application: CreatedMergeApplication | None, user_id: str) -> bool:
          """Record the validation, and return whether its details are stored."""
  ```

  - Today the gate stores a failing validation itself, in `_store_result`, through four
    collaborators: `node_id_reader`, `migration_counter`, `record_builder` and `result_store`.
    They leave the gate and become the collaborators of the merge's implementation.
  - The merge's implementation holds the body of `_store_result`: it stores the pre-merge result
    of the branch when the validation refuses the merge, and stores nothing otherwise.
  - The rebase's implementation writes the validation records on the steps of the application,
    for an accepted plan and for a refused one. It never writes the pre-merge result of the
    branch.
  - The value that it returns is the `stored` of today, which adds
    `MERGE_DETAILS_NOT_SAVED_ADVICE` to the refusal text when false.
- One change of order follows. The rebase's implementation needs the IDs of the steps, so the
  gate calls the recorder after it created the application. Today a refused merge stores its
  result first and creates its application second. When the application cannot be created, the
  gate still calls the recorder, with no application, so a merge stores its result as today.

### `core/schema_change/merge_application_repository.py::MergeApplicationRepository`

One repository class and one set of queries serve both types. No query is copied.

- The property `branch` of an application is renamed to `target_branch` in every query and in
  the model, as a first change with no change of behaviour ([../research.md](../research.md),
  R14).
- New constructor value, an application scope: the application type, and the property that names
  the branch of the user (`source_branch` for a merge, `target_branch` for a rebase).
- Three places use the scope: the creation of an application, for the type,
  `MergeApplicationQuery`, and `MergeApplicationDeleteUnappliedQuery`. The other queries select by the ID of an application or
  of a step and do not change.
- `MergeApplicationDeleteUnappliedQuery` selects by `source_branch` alone today, which only a
  merge of that branch holds. It gets a filter on the application type, because the loads of a
  branch hold the same `target_branch` as its rebase application.
- `create_merge_application` takes `source_branch` and `target_branch` and stores what it is given.
  The gate gives the source and the target of the operation, so a merge stores the branch of the
  user in `source_branch`, and a rebase stores the default branch there.
- The methods that find or delete an application of a branch take `branch`, the branch of the user,
  in place of `source_branch`. The scope names the property that they compare it with.
- The creation also stores `branched_from` for a rebase.
- One new method: delete the application of the scope for a branch whatever its status. It is
  `MergeApplicationDeleteUnappliedQuery` without its status filter, so the query takes the
  statuses to delete as a parameter.
- The methods of `core/schema_change/protocols.py::MergeApplicationStore` keep their names in
  this work.

### `core/schema_change/replay/step_runner.py::SchemaReplayStepRunner`

The runner stores a step as running, runs it, and stores it as applied. It runs a step in one of
two ways, which are private methods today:

- a step that saves the schema (`_save_and_migrate`): the runner builds a candidate from the
  registry schema of the target branch and the operations of the step, and the schema update
  executor saves the candidate and runs its migrations in one call;
- any other step (`_migrate`): the runner runs the migrations of the planned schemas of the step.

The first way is how a merge writes the schema of the default branch. A rebase cannot use it: the
stored schema of the rebased branch already holds the branch's operations, so that candidate has
no difference and no migration. Both ways become collaborators, and the runner keeps the status
writes:

```python
class StepSchemaSaver(Protocol):
    async def save_and_migrate(self, *, step_id: str, step: PlannedStep, target_branch: Branch, at: Timestamp,
                               node_scope: MigrationNodeScope, operation_ats: Sequence[Timestamp],
                               context: InfrahubContext, user_id: str) -> None: ...
```

- The merge's implementation holds the body of `_save_and_migrate`, with its collaborators
  (`candidate_builder`, `executor`, `schema_manager`).
- The rebase's implementation writes the schema differences of the step against the stored
  schema of the branch ([../research.md](../research.md), Point 3), then runs the migrations of
  the planned schemas of the step.
- `_migrate` moves to a class of its own, a step migrator, which holds `migration_runner`. The
  runner uses it for a step that does not save the schema, and the rebase's saver uses it after
  its write.
- The merge builds its migration runner with `MigrationExecutor.WORKFLOW`. The rebase builds its
  own with `MigrationExecutor.DIRECT`, as PR 3 does for the combined calculation, so that the
  migrations of a step stop with the rebase and run in the upgrade command.

### `core/merge/schema_step_applier.py::MergeSchemaStepApplier`

This class runs the steps of both directions, copies the metadata of the schema vertices before
the first step that saves the schema, builds the error of a failed step, runs the final check and
completes the application. The rebase uses it. The first version of this document gave the rebase
its own applier and moved the loop to a third class; neither is needed.

What differs, and what carries it:

- **The branch that the steps write to.** Today `destination_branch`. The applier takes
  `OperationBranches` and writes to its target: the default branch for a merge, the rebased branch
  for a rebase.
- **The node sets.** `scope_resolver` is a collaborator already, and it gets the two roles. The applier asks it for the
  scopes when it runs the steps, which is after the move. The resolver of the rebase resolves
  both sets to node IDs before the move and returns the resolved sets.
- **The copy of the metadata of the schema vertices.** The applier runs it before the first step
  that saves the schema, through `metadata_store`. It keeps the `updated_at` and `updated_by` of
  every schema vertex for a rollback. Whether a rebase needs it is not verified: the first task
  of PR 4 reads whether a schema save on a branch other than the default branch changes these
  values, and the rebase passes the store of the merge or one that copies nothing.
- **The part named in the error of a failed step.** The applier names the save of the schema for
  a step that saves it, and the migrations otherwise. This is right for a rebase with no change.
- **The value that `apply` returns.** It is the difference between the registry schema of the
  target branch before the steps and after them, and `apply` reads the schema after the steps
  before the final check. The read moves after the final check, because the final check of a
  rebase loads the stored schema of the branch into the registry. A merge returns the same
  value.
- **The final check.** Today `_run_final_check` validates on every node the difference between
  the schema at `branched_from` and the schema after the last step. It moves to a collaborator:

  ```python
  class StepsFinalCheck(Protocol):
      async def check(self, *, application_id: str, gate_result: MergeSchemaGateResult,
                      step_timestamps: Sequence[Timestamp]) -> None: ...
  ```

  The rebase passes a check that reads the stored schema of the branch with validation and
  compares it with the final schema of the plan. When they are the same, it runs the final check
  of the merge on the branch, which it receives as a collaborator.
- **The completion.** Today `_complete` writes one schema change on the default branch for each
  step of the branch. It moves to a collaborator:

  ```python
  class StepsCompletion(Protocol):
      async def complete(self, *, application_id: str, gate_result: MergeSchemaGateResult,
                         step_timestamps: Sequence[Timestamp], user_id: str) -> None: ...
  ```

  The rebase passes a completion that runs
  `core/schema_change/rebase_updater.py::RebaseSchemaChangeUpdater` and sets the application to
  `applied`, in one transaction.

The class and its errors (`MergeSchemaStepFailedError`, `MergeFinalCheckFailedError`) keep their
names in this work. A rename to names that fit both operations is a separate change with no
change of behaviour.

### `core/merge/rollback_handler.py::MergeRollbackHandler`

Today it reverts the graph of the default branch, realigns the stored schema hash and the registry
schema of the default branch, closes the application as reverted or as failed, restores the source
branch and lifts the write block. It never raises, and it returns whether the rollback completed.
The rebase uses it, so that the order, the locks and the handling of a pass that fails are written
once.

What differs, and what carries it:

- **The graph revert.** Today `diff_merger.rollback` and `diff_merger.merge_started`. New
  collaborator:

  ```python
  class GraphReverter(Protocol):
      has_started: bool    # whether the operation began to write the graph
      async def revert(self, *, started_at: Timestamp, step_timestamps: Sequence[Timestamp]) -> None: ...
  ```

  The merge passes the diff merger, which has both already; its attribute `merge_started`
  is renamed to `has_started`. The rebase passes a reverter that
  runs `core/rollback.py::GraphRollbacker` at the step timestamps on the branch and the global
  branch, then the restore pass, then `GraphRollbacker` at the rebase time on the global branch
  only ([../research.md](../research.md), R7).
- **The branch whose schema is realigned.** Today `destination_branch`. It becomes the target
  branch, as in the step applier.
- **The state that is restored last.** Today the source branch gets its `branched_from` and
  `OPEN`, and the write block is lifted. New collaborator:

  ```python
  class OperationStateRestorer(Protocol):
      async def restore(self, *, pre_state: PreMergeState, user_id: str) -> None: ...
  ```

  The merge passes today's code. The rebase restores `branched_from`, the status from
  `status_before_rebase`, and clears the two properties of the branch.
- `PreMergeState` holds what both need: the time of the capture, the `schema_changed_at` of the
  target branch and the `branched_from` of the source branch. `source_branched_from` is a required
  `str`. For a rebase it holds the `branched_from` of the rebased branch.

### `core/schema_change/staging/apply_state.py::StagedApplyStateReader`

Its `read(*, branch, operation_started_at, now)` decides from three inputs: when the work
started, the grace period, and whether the worker named in the token of a lock is active. Only the
lock namespace is fixed in the class.

- The lock namespace becomes a constructor value. The staged apply passes its namespace, and the
  rebase passes its own.
- `RebaseGate` calls it with `rebase_started_at` of the branch.
- The states `NONE`, `RUNNING`, `STOPPED` and `STOPPED_WITHOUT_LOCK` apply to a rebase as they
  are. A rebase never reads `LEFT_RUNNING`, which the reader does not return. The texts of
  `describe_unfinished_apply` stay with the staged apply.

### `core/rollback.py::GraphRollbacker`, `core/merge/application_closer.py::MergeApplicationCloser`, `core/merge/schema_realigner.py::DestinationSchemaRealigner`

No change. `MergeApplicationCloser` works on the records of the repository, which is built for
the type `rebase`.

### `core/schema_change/replay/renamed_field_detector.py::RenamedFieldChangeDetector`

- New constructor value, which PR 4 adds: the sides whose rename refuses the operation, as a set of
  `ConflictSide`. The merge passes both sides, which is its rule today. The rebase passes the default
  branch only, because the conflict rule of FR-003 decides when the branch renamed the attribute
  ([../research.md](../research.md), R4).
- The detector reads the conflicts of the diff only when the set holds the branch.

### `core/schema_change/replay/renamed_kind_node_detector.py::RenamedKindNodeChangeDetector`

The detector refuses a change to a node of a renamed kind when nothing carries that change to
the new vertex of the node. The rule is the same for a merge and a rebase; what is carried
differs ([../research.md](../research.md), R4).

- The branch renamed the kind: no change for either. The detector counts the nodes that the
  default branch deleted, gave an attribute or gave a peer.
- The default branch renamed the kind: the detector counts only the nodes to which the branch
  added an attribute, because the graph merge carries the branch's other changes to the new
  vertex. A rebase has no graph merge.
- New constructor value: the changes of the branch that count for a kind that the default branch
  renamed, as edge types with their statuses and the words of the refusal text. The merge passes
  the added attribute. The rebase passes every edge type that a node vertex can hold.
- `core/schema_change/kind_node_change_repository.py::KindNodeChangeRepository` reads the nodes
  whose vertex has an open edge of the branch with one of these types and statuses, in either
  direction.

### `core/schema_change/queries/branch_deletion.py::SchemaChangeDeleteByBranchQuery`

- Also deletes the application of the type `rebase` whose `target_branch` is the deleted
  branch, with its steps, their records and the schema changes that it owns.

## Components that only a rebase has, in `backend/infrahub/core/rebase/`

Each one is either the order of the operation, a query of the graph rebase, or the rebase's
implementation of a collaborator named above.

### `RebaseOrchestrator` (`orchestrator.py`)

Runs steps 1 to 11 of the plan for one branch, with one order for a rebase with steps and a
rebase with none: an empty plan runs no step, no final check and no first closing transaction. A rebase and a merge share their parts and not
their order: a merge blocks writes on two branches and runs the graph merge, and a rebase moves
the edges of one branch.

```python
class RebaseOrchestrator:
    async def rebase(self, *, context: InfrahubContext, user_id: str) -> RebaseResult: ...
```

- The branch and the default branch are constructor values.
- `RebaseResult` holds `rebase_at`, `previous_branched_from`, `branch_diff` (the changes of the
  branch from before the rebase, or none when no event is sent) and `migrations`. The flow builds the
  events from them. PR 4 replaces `migrations` by the application ID or none, and by what the rebase
  changed in the schema of the branch.
- Collaborators of PR 3: the gate of the staged apply, `RebaseGate`, `RebaseLocker`, the ender of
  stopped rebases, `StaleLockCleaner`, the lock registry, the diff locker, the branch state store, the
  refresh announcer, `BranchDiffUpdateRequester`, the reader of the changes of the branch, the
  conflict checker, the schema rebaser, the graph rebaser, `BranchedFromMover`, the rollback handler,
  a clock and a logger.
- PR 4 adds the gate of the merge and the step applier, and removes the conflict checker and the
  schema rebaser.

### `RebaseGate` (`gate.py`)

The one class that tells whether a rebase of a branch runs or stopped, and that holds each refusal.
`refusals.py` holds the texts.

```python
class RebaseGate:
    async def read_state(self, *, branch: Branch) -> StagedApplyState: ...
    async def read_state_of_started_rebase(self, *, branch_name: str, started_at: Timestamp) -> StagedApplyState: ...
    async def refuse_rebase(self, *, branch: Branch) -> None: ...            # while a rebase runs
    async def refuse_deletion(self, *, branch: Branch) -> None: ...          # until the rebase has ended
    def refuse_deletion_under_rebase_lock(*, branch: Branch) -> None: ...    # for the deletion task
    def refuse_merge_request(*, branch: Branch) -> None: ...                 # ValidationError, for a mutation
    def refuse_merge(*, branch: Branch) -> None: ...                         # MergeRefusedError, for the merge task
    def refuse_write(*, branch: Branch) -> None: ...                         # BranchNeedsRebaseError
```

The last four are static methods, which read only the start time of the branch object.
`refuse_deletion` and `refuse_deletion_under_rebase_lock` accept a branch with the status `DELETING`
whose rebase stopped.

### Other classes that PR 3 adds

- `RebaseLocker` (`rebase_locker.py`): deletes the rebase lock of a branch when its holder is not an
  active worker, takes the lock, then reads the branch from the database again.
- `BranchDeletionGuard` (`deletion_guard.py`): holds that lock while the deletion task deletes the
  branch, after it read that no rebase of the branch is left to end.
- `StoppedRebaseScanner` (`stopped_rebase_scanner.py`): submits one task for each stopped rebase.
- `BranchedFromMover` (`branched_from_mover.py`): `read_before_move` reads what the move changes, which
  is the owner lists that the branch keeps and the nodes whose agnostic fields may be retired. `move`
  runs the transaction that moves `branched_from`.
- `RebaseConflictChecker` (`conflict_checker.py`): the conflict rule of a rebase and the resolutions of
  the owner lists, until PR 4 adds `RebaseConflictGate`.
- `CombinedSchemaRebaser` (`combined_schema.py`): the combined calculation, until PR 4 deletes it.
- `MessageBusBranchRefreshAnnouncer` and `SilentBranchRefreshAnnouncer` (`refresh_announcer.py`), and
  `StoredDiffBranchChangesReader` and `NoBranchChangesReader` (`branch_changes_reader.py`): the second
  of each pair is for a rebase that sends no event.
- `BranchDiffUpdateRequester` (`core/diff/update_requester.py`): updates the diff of a branch, and
  requests it once more when it ends before a given time. The pre-merge calculation and the rebase use
  it.
- `protocols.py`: the protocols of the collaborators that the unit tests replace.

### Heartbeat of a command that holds locks (`services/`)

- `HeartbeatWriter` (`services/protocols.py`) has two implementations in `services/component.py`:
  `WorkerHeartbeatWriter` for an API server and a task worker, and `CommandHeartbeatWriter` for a
  command. The command writes the key `workers:command:active:<worker identity>`.
- `WorkerHeartbeatReader` (`services/component.py`) reads the active processes from the cache, for a
  process that has no worker component. It implements `WorkerLiveness`. A command that writes a
  heartbeat is active, and no list of workers holds it.
- `WorkerHeartbeat.beating()` (`services/heartbeat.py`) writes the heartbeat for the length of a block,
  and tells whether the first heartbeat was written within 15 seconds.

### `BranchGraphRebaser` (`graph_rebaser.py`) and its queries (`core/query/branch.py`)

- Every rebase runs four passes, each in batches that commit on their own
  ([../research.md](../research.md), Point 8). They replace `RebaseBranchQuery`, which is removed.
  Each query is anchored on the index of the `branch` property of each edge type:
  - `RebaseMoveEdgesQuery`: for each edge of the branch that is open at the rebase time, starts
    before it and holds no stored start time, store `from` in `rebase_previous_from` and set
    `from` to the rebase time;
  - `RebaseStartTimesRestoreQuery`: for each edge that holds the property, set `from` back and
    remove the property;
  - `RebaseClosedEdgesDeleteQuery`: delete each edge of the branch whose `to` is before the
    rebase time, and each vertex that this leaves with no edge, except the `NoOwner` vertex;
  - `RebaseStartTimesRemoveQuery`: remove the property.
- After the last batch of the move, one transaction of `BranchedFromMover` sets `branched_from` of the
  branch, saves the branch, writes the owner lists that the branch keeps and runs the retirement of
  the agnostic fields. Until PR 4 it also updates the stored schema changes of the branch.
  `Branch.rebase` and `Branch.rebase_graph`
  are removed: the passes are in `BranchGraphRebaser`, and the status is written by
  `RebaseBranchStateStore`.
- Each pass selects what is left to do, so a pass that stopped can run again.

### Rebase implementations of the shared collaborators

PR 3 adds `RebaseGraphReverter` and `RebaseStateRestorer`, in `rollback_parts.py`. PR 4 adds the
others.

- `RebaseConflictGate` (`DataConflictGate`): the rule of FR-003, moved from
  `RebaseConflictChecker` (`_rebase_keeps_branch_side` and `_build_unrebasable_conflicts_message`),
  with the same texts.
- `RebaseScopeResolver` (`MergeScopeResolver`): the two node sets of FR-006. It takes the resolver of
  the merge and the `branched_from` from before the rebase.
- `RebaseValidationRecorder` (`GateValidationRecorder`): it stores the outcomes of each step under the
  step, and the outcomes of the data under the application.
- `SchemaDifferenceSaver` (`StepSchemaSaver`).
- `RebaseFinalCheck` (`StepsFinalCheck`).
- `RebaseCompletion` (`StepsCompletion`).
- `RebaseGraphReverter` (`GraphReverter`).
- `RebaseStateRestorer` (`OperationStateRestorer`).
- One implementation that returns nothing, of `StagedSchemaChangeReader`.

### `RebaseBranchStateStore` (`state_store.py`)

The writes of the status and the two properties of the branch. Each write is one statement that reads
the stored branch, so a branch object that was read earlier replaces no other property.

```python
class RebaseBranchStateStore:
    async def refresh(self, *, branch: Branch) -> None: ...                         # gives the object the stored values
    async def start(self, *, branch: Branch, at: Timestamp) -> None: ...            # NEED_REBASE and both properties
    async def restore(self, *, branch: Branch, user_id: str) -> None: ...           # status from before, properties cleared
    async def restore_with_branched_from(self, *, branch: Branch, branched_from: Timestamp, user_id: str) -> None: ...
    async def open(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None: ...  # OPEN, new hash, properties cleared
    async def open_unless_upgrade_needed(self, *, branch: Branch, schema_hash: SchemaBranchHash, user_id: str) -> None: ...
    async def set_status_outside_rebase(self, *, branch: Branch, status: BranchStatus) -> None: ...
    def cache_branch_object(self, *, branch: Branch) -> None: ...                   # the cache holds this object itself
    async def list_started(self) -> list[BranchGetRebaseStartedQueryResult]: ...    # name and start time
```

- Each write of a rebase replaces the cached copy of the branch, unless that copy has another schema
  hash than the branch. The next refresh of the branches then loads the stored schema.
- `start` raises `ValidationError` when the stored status is not `OPEN`, `NEED_REBASE` or
  `NEED_UPGRADE_REBASE`, or when the start time is not later than the stored `branched_from`. It
  raises `ValueError` when a start time is stored already, and `BranchNotFoundError` when the branch
  was deleted.
- A merge saves `MERGING` under the global graph lock, then calls `RebaseGate.refuse_merge` on the
  branch object, which holds the stored start time after the save. The database therefore accepts
  either the start of the rebase or the start of the merge, whichever it stores first.
- The start, the restore and the end run again after a transient error of the database.
- `set_status_outside_rebase` is for a writer that is not a rebase, such as the upgrade. While
  the database holds a start time, the status is stored in `status_before_rebase` and the branch keeps
  `NEED_REBASE`.
- `list_started` leaves out a branch with the status `DELETING`.
- `Branch.update` never writes the two properties, and does not write the status while the database
  holds a start time.

### `StoppedRebaseEnder` (`stopped_rebase_ender.py`)

```python
class StoppedRebaseEnder:
    async def end_if_stopped(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome: ...
    async def end(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome: ...
    async def end_under_graph_lock(self, *, branch: Branch, user_id: str) -> StoppedRebaseOutcome: ...
```

- `end_if_stopped` is for a caller that holds no lock: it reads the state, takes the rebase lock and
  calls `end`. The task of the watcher calls it. The orchestrator holds the lock and calls `end`.
- `end` deletes the global graph lock and the global schema lock when their holder is not an active
  worker, takes the global graph lock and calls `end_under_graph_lock`. The orchestrator calls
  `end_under_graph_lock` when it finishes its own rebase after a failure, because it holds that lock.

- `StoppedRebaseOutcome`: rolled back, finished, status restored, or nothing to end.
- It reads the application of the stopped rebase and the timestamps of its steps, then calls:
  - the shared rollback handler, for an application that is `running` or `failed`;
  - the deletion pass, the removal pass and `RebaseBranchStateStore.open_unless_upgrade_needed`, for
    an application that is `applied`. The branch keeps `NEED_UPGRADE_REBASE` when that was its status
    before the rebase, because no graph migration follows (FR-009);
  - the restore pass and `RebaseBranchStateStore.restore`, when the stopped rebase has no
    application and the `branched_from` of the branch is earlier than `rebase_started_at`;
  - the deletion pass, the removal pass and `RebaseBranchStateStore.open_unless_upgrade_needed`, when
    it has no application and `branched_from` is at or after `rebase_started_at`: a rebase with no
    step whose move ended. The branch keeps `NEED_UPGRADE_REBASE` when that was its status before the
    rebase, because no graph migration follows.
- PR 3 has no application, so it holds only the last two. PR 4 adds the first two and gives the ender
  the rollback handler.
- The rollback handler and its two rebase parts take the branch as a constructor value, and
  `build_stopped_rebase_ender` takes no branch in PR 3. PR 4 gives the factory the branch.
- The rollback handler needs the `schema_changed_at` of the branch from before the rebase
  (`PreMergeState.target_schema_changed_at`). Where the ender of another process reads it is not
  decided ([../plan.md](../plan.md), "Open points of the plan").
- The orchestrator and the watcher call it for the states `STOPPED` and `STOPPED_WITHOUT_LOCK`
  ([../research.md](../research.md), R8).

## Entry points

### `core/branch/tasks.py::rebase_branch` (existing flow)

- Keeps its parameters: the branch name, the context and `send_events`.
- Resolves the singletons at its top, builds the orchestrator through `core/rebase/factory.py`
  and calls it.
- Keeps what follows a successful rebase: the events, `migrate_branch` and the refresh of the
  diffs.
- `rebase_branch_during_upgrade` is a second flow for the upgrade command, which has no worker
  component and no message bus. It sends no event and no message, and reads the active workers with
  `WorkerHeartbeatReader`. Both flows call `_rebase_branch`.
- Both flows run the migrations of the rebase in their own process (`MigrationExecutor.DIRECT`), so
  that the migrations stop with the rebase.
- `cli/db.py::trigger_rebase_branches(db, branches, heartbeat)` writes the heartbeat of the command
  while it rebases the branches. When the first heartbeat is not written, it rebases no branch and
  exits with code 1.
- Raises `ValidationError` for a refusal, as today. `cli/db.py::_rebase_branch_and_report`, which
  `trigger_rebase_branches` calls for each branch, reports each error and goes on with the next
  branch. A refusal (`ValidationError`) and a rebase that rolled back (`RebaseRolledBackError`)
  leave the exit code 0. Any other error is unexpected, such as a rebase that could not be ended
  (`RebaseNotEndedError`), or a graph migration that fails after the rebase
  (`MigrationFailureError`), which does not undo the rebase. The command prints its traceback and
  exits with code 1 after the last branch.
- PR 3 moves the conflict rule, the combined calculation and the inline transaction to
  `RebaseConflictChecker`, `CombinedSchemaRebaser` and `BranchedFromMover`. PR 4 deletes the combined
  calculation (`MergeSchemaAnalyzer` and `_validate_rebase_constraints`).

### `tasks/merge_watcher.py` (existing flow)

- After its scan of failed merges, it reads the branches whose `rebase_started_at` is set, and
  submits one task for each one whose rebase reads `STOPPED` or `STOPPED_WITHOUT_LOCK`.
- A new workflow, `BRANCH_REBASE_END_STOPPED` in `workflows/catalogue.py`, runs the flow
  `core/branch/tasks.py::end_stopped_rebase`, which takes a branch name and calls
  `StoppedRebaseEnder.end_if_stopped`.

### Mutations and tasks that `RebaseGate` refuses

- `BranchRebase.mutate`: also refuses when the state of the branch reads `RUNNING`. A stopped
  rebase does not refuse: the flow ends it first. The gate of the staged apply also refuses a branch
  whose apply of a staged schema change runs or stopped. `RepositoryImportGuard.refuse_rebase` also
  refuses a branch on which the import of a repository has not finished (`INCOMPLETE`), unless the
  status of the branch is `NEED_REBASE`, which refuses the writes of an import. The rebase of an
  upgrade does not run this check.
- `BranchDelete.mutate` and the deletion task: also refuse when `rebase_started_at` of the branch,
  read from the database, is set, except for a `DELETING` branch whose rebase stopped.
- `BranchMerge.mutate`, the merge of a proposed change and the merge task: also refuse when
  `rebase_started_at` of the source branch is set.
- A write on the branch raises `BranchNeedsRebaseError` with a text that names the rebase.

### `graphql/queries/schema_change.py`

- The field `branch` of `InfrahubSchemaChangeApplication` becomes `target_branch`
  (`graphql/types/schema_change.py`).
- `InfrahubSchemaChangeRebaseApplication`, with a resolver beside
  `infrahub_schema_change_merge_application_resolver`. Both call one reader function, which takes
  the application type and the branch
  (`graphql/resolvers/schema_change.py::get_latest_merge_application_node` today).

## Defect fixes

Each is one query or one method, in a module that no later pull request of this work edits.

- `core/query/node.py::NodeListGetAttributeQuery`: both orders get `status ASC` as their third
  key (FR-015).
- `core/migrations/query/attribute_rename.py::AttributeRenameQuery` (FR-016):
  - An attribute holds one value and one protected flag. For `HAS_VALUE` and `IS_PROTECTED`, the
    query copies the latest edge of the type, not the latest edge to each peer. A change of
    either one on a branch writes no `deleted` edge for the inherited edge, so the latest edge to
    each peer also copies the inherited one.
  - An attribute can hold several owners and several sources
    (`dev/knowledge/backend/ownership.md`). For `HAS_OWNER`, `HAS_SOURCE` and every other edge
    type, the query keeps the latest edge to each peer, as today. A change of the owners or of
    the sources on a branch writes a `deleted` edge for each inherited edge that it removes, so
    the query does not copy those.
  - The edges of the old attribute end as they do today, also those that are not copied.
  - "Latest" uses the full edge order, with the status, so that the choice is also right on a
    rebased branch, where every edge of the branch starts at the same time. Today's rebase
    produces such a branch, so the tests of this fix cover it before any other pull request
    exists.
- `core/diff/enricher/labels.py::DiffLabelsEnricher`: a relationship of a node whose kind the
  schema does not hold gets no label.

## Errors

- A refusal of the gate reaches the user as a `ValidationError` whose text is the refusal text.
- A rebase that rolled back raises `RebaseRolledBackError`, a `MigrationFailureError`, with the failed
  step and its error.
- A rebase refused because one runs raises `ValidationError`.
- No new error type is added to the GraphQL error catalogue.

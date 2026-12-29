# Branch Status Enforcement

> Part of: `dev/knowledge/backend/` | Related: [architecture.md](architecture.md), [mutations.md](mutations.md), [schema-change-rebase.md](schema-change-rebase.md)

How Infrahub enforces read-only constraints on branches based on their lifecycle status.

## BranchStatus Enum

`backend/infrahub/core/branch/enums.py`

| Value | Meaning | Mutations allowed |
|-------|---------|-------------------|
| `OPEN` | Active, writable | All |
| `NEED_REBASE` | Behind main; must rebase before changes. Also the status of a branch from the start of its rebase until the rebase ends ([Status during a rebase](#status-during-a-rebase)) | `BranchRebase`, `BranchDelete`, `BranchCreate`, `ProposedChangeCreate`, `SchemaChangeBeforeMergeResultCalculate`, `SchemaChangeStagedDiscard` |
| `NEED_UPGRADE_REBASE` | Graph version older than `GRAPH_VERSION`, set by an upgrade | All, except `BranchMerge` and the merge of a proposed change |
| `DELETING` | Deletion in progress (internal) | None |
| `MERGING` | Merge in progress; branch and default branch write-blocked | `BranchDelete` (of uninvolved branches), `SchemaChangeBeforeMergeResultCalculate` (returns the merge task when available), `SchemaChangeStagedDiscard` |
| `MERGE_FAILED` | A merge died (worker killed mid-merge), or its in-process rollback did not complete; branch and default branch stay write-blocked until recovery | `BranchDelete` (of uninvolved branches), `SchemaChangeStagedDiscard` |
| `MERGED` | Successfully merged; permanently read-only | `BranchDelete` only |

`NEED_UPGRADE_REBASE` is not checked by `BranchStatusChecker` or the middleware, so writes are allowed. The `BranchMerge` mutation refuses it (`Cannot merge branch '<name>' with status 'NEED_UPGRADE_REBASE'`), the update of a proposed change to `MERGED` refuses it (`The branch must be upgraded and rebased prior to merging the proposed change`), and the merge flow skips a branch that is not `OPEN`, except a branch that holds `rebase_started_at`, which it refuses ([Requests refused while a rebase has not ended](#requests-refused-while-a-rebase-has-not-ended)).

`MERGED` is terminal — there is no transition back to `OPEN`. `MERGING` is transient: it becomes `MERGED` on success, reverts to `OPEN` if the merge rolls back, or is flipped to `MERGE_FAILED` if the merge worker dies or the rollback of the merge does not complete. `MERGE_FAILED` is cleared only by recovery (it returns the branch to `OPEN`).

A branch carries one status, not a history of them: `Branch` is a `StandardNode`, outside branch-aware versioning. A time-travel read (`at=...`) therefore cannot reconstruct which branches existed, or what status they held, at a past time. Select branches by their current state and document the answer as "as the branch list stands now" — a row set filtered partly by the requested time and partly by today's status answers as of neither.

### Failed merge detection

`backend/infrahub/core/merge/failure_identifier.py`

A merge holds the global `all_branches` merge lock for its whole `MERGING` window; the lock token encodes the holder's `worker_id`. When the holding worker dies, the lock stays held by a `worker_id` that is no longer in the active-worker set. `MergeFailureIdentifier.scan` flips such a branch `MERGING → MERGE_FAILED` (after a configurable grace period, `INFRAHUB_MERGE_FAILURE_GRACE_PERIOD_SECONDS`, that absorbs a transient heartbeat blip) and updates the `merge:protected` key to `"{branch}::MERGE_FAILED"`. It runs from the recurring `MERGE_WATCHER` workflow (one-minute cron, single-flighted), from a check at server startup, and the recurring scan also reconciles the cache key against the durable branch status so protection self-heals after a restart or cache flush. The scan keeps a key that no branch status stands for while a live worker holds the merge lock, because a merge sets the key before it saves its branch as `MERGING`. A healthy in-progress merge (lock held by a live worker) is never flagged.

## Status during a rebase

`backend/infrahub/core/rebase/`

A rebase gives its branch the status `NEED_REBASE` from its start until it ends, so every enforcement point below
refuses a write on the branch with the error of a `NEED_REBASE` branch, and with a text of its own
([Requests refused while a rebase has not ended](#requests-refused-while-a-rebase-has-not-ended)).
`RebaseBranchStateStore` saves the status together with two properties of the `Branch` vertex:

| Property | Value |
|----------|-------|
| `rebase_started_at` | The time at which a worker started a rebase of the branch. Null when no rebase runs or stopped |
| `status_before_rebase` | The status of the branch before that rebase. Null when `rebase_started_at` is null |

- The start of a rebase stores the status as `status_before_rebase`, then sets `NEED_REBASE` and `rebase_started_at`.
  It refuses a start time that is not later than the stored `branched_from`, with a `ValidationError` (`The rebase of
  branch '<name>' cannot start, because the clock of this worker is behind the time at which the branch was created
  or last rebased. The branch is unchanged. Rebase the branch again.`), and then writes nothing: see [What ends a
  stopped rebase](#what-ends-a-stopped-rebase). The rebase releases its lock and sends the message of its end.
- The start refuses a branch whose stored status is not `OPEN`, `NEED_REBASE` or `NEED_UPGRADE_REBASE`
  (`STATUSES_THAT_ACCEPT_A_REBASE`), such as a branch whose merge saved `MERGING` after the rebase read the branch.
  It raises a `ValidationError` (`The rebase of branch '<name>' cannot start, because the status of the branch is
  <status>. The branch is unchanged.`) and writes nothing.
- A refusal by the checks of the rebase, or an error or a cancellation before the rebase holds the global graph
  lock, sets the status back to `status_before_rebase` and clears both properties. An application that is still
  `running` is closed as `rolled_back` first, so that a worker that stops in between leaves a start time that another
  end reads.
- An error or a cancellation under the global graph lock reads the branch again from the database, then calls
  `StoppedRebaseEnder.end_under_graph_lock` (`RebaseOrchestrator._end_failed_rebase`), because the database can commit
  a transaction whose reply never arrives. The rebase is rolled back or finished by the rules of [What ends a stopped
  rebase](#what-ends-a-stopped-rebase). When the read or the end fails, the branch keeps `rebase_started_at`, and the
  next rebase of the branch or the merge watcher ends the rebase.
- A rebase that succeeds sets `OPEN` and clears both properties (`RebaseBranchStateStore.open`). The rebase task then
  runs the graph migrations of the branch (`migrate_branch`).
- A rebase that `StoppedRebaseEnder` finishes clears both properties with
  `RebaseBranchStateStore.open_unless_upgrade_needed`: the branch becomes `OPEN`, unless its status from before the
  rebase is `NEED_UPGRADE_REBASE`, which it then keeps until a rebase that succeeds. The ender runs no graph migration
  of the branch. When the rebase that raised the error is the one that is finished, its task runs them.

Each write of `RebaseBranchStateStore` is one statement on the `Branch` vertex, in `core/query/branch.py`:
`RebaseStateStartQuery`, `RebaseStateRestoreQuery`, `RebaseStateEndQuery` and `BranchStatusOutsideRebaseSetQuery`.

- The statement takes the write lock of the vertex, then reads the stored status and the two stored properties. It
  does not read them from the branch object of its caller, which a rebase holds for minutes.
- It sets only the status, the two properties, the schema hash at the end of a rebase that moved the branch, with
  `schema_changed_at` when that hash differs from the stored one, the `branched_from` that the rollback of a rebase sets
  back, `updated_at` and `updated_by`. A description or a schema
  hash that another writer saved during the rebase stays.
- After the statement, the branch object of the caller holds the stored values of the properties that the statement
  sets.
- The writes of a rebase (the start, the restore and the end) run again after a transient error of the database
  (`retry_db_transaction`). `BranchStatusOutsideRebaseSetQuery` does not, because the object conversion runs it in
  its own transaction.
- Each write of a rebase replaces the cached copy of the branch in the process, unless that copy has another schema
  hash than the branch. The process has then not loaded the stored schema of the branch, for example a worker that
  ends the rebase of another worker. `update_branch_registry` loads a schema only when the cached hash differs from
  the stored hash, so the copy stays and the next refresh of the branches loads the schema.

The save of an existing branch (`Branch.save`, which runs `BranchUpdateQuery`) writes every other property of its
branch object. It never writes `rebase_started_at` and `status_before_rebase`, and it does not write `status` while
the stored branch holds `rebase_started_at`, so a writer that read the branch before a rebase started, such as a
schema load, leaves the state of that rebase. After the save, the branch object holds the stored values of these
three properties. The statement takes the write lock of the vertex before it reads `rebase_started_at`. The creation
of a branch writes every property. A save still writes the status of its branch object when the stored branch holds
no `rebase_started_at`: a branch object that was read during a rebase and saved after that rebase ended writes
`NEED_REBASE`, with no start time.

A writer other than the rebase of a branch sets the status of that branch with
`RebaseBranchStateStore.set_status_outside_rebase`: the upgrade (`mark_branches_needing_rebase`, which sets
`NEED_UPGRADE_REBASE`) and the object conversion (which sets `NEED_REBASE` on the other branches). While the branch
holds `rebase_started_at`, the method saves the status as `status_before_rebase` and leaves `NEED_REBASE`, so a
rebase that sets the status back gives the branch the status of that writer. A rebase that then moves the branch
replaces it as described above.

### The rebase lock and the state of a rebase

A rebase holds the lock of its branch in the namespace `branch-rebase` (`BRANCH_REBASE_LOCK_NAMESPACE`) from
before it sets `NEED_REBASE` until it ends. It takes the global graph lock after its checks and holds it until the
branch is `OPEN`, so the steps of the rebase and its rollback run under that lock. The deletion task of a branch holds the
same lock while it deletes the branch ([Requests refused while a rebase has not
ended](#requests-refused-while-a-rebase-has-not-ended)).

Every rebase runs its schema migrations in the process that runs the rebase (`build_rebase_step_applier` gets
a runner with `MigrationExecutor.DIRECT`). The migrations are a subflow run of the rebase, not a run that the
task manager gives to a worker, so they stop when the worker of the rebase stops or when the run of the rebase is
cancelled. A rebase whose lock a worker that is not active holds therefore has no migration that still writes, and
the end of that rebase does not open a branch that another worker migrates.

A rebase that runs beside other workers deletes neither the global graph lock nor the global schema lock. A worker
reads as not active once 15 seconds have passed since its last heartbeat, and a worker that misses its heartbeats can
still write the graph under those locks. Two operations delete them when their holder is not an active worker
(`StaleLockCleaner.clear_if_holder_dead` with `GLOBAL_LOCKS_OF_A_REBASE`):

- the end of a stopped rebase (`StoppedRebaseEnder.end`), because the stopped rebase can hold both. It then takes the
  global graph lock itself, and writes the branch under it. A rebase or a merge of another branch therefore waits
  until the stopped rebase is ended;
- a rebase that an upgrade runs, because no worker then runs the `clean-up-deadlocks` task.

A lock that a worker left for another reason, such as an apply of a staged schema change on another branch, stays
until its own recovery or the `clean-up-deadlocks` task deletes it: see [The locks of an
apply](schema-change-apply.md#the-locks-of-an-apply).

Known limit: the end of a stopped rebase deletes the global locks of any holder that is not an active worker, so it can
still delete the lock of a worker that misses its heartbeats. That worker finds out at its next write that needs the
start time of its rebase ([A rebase that another worker ended](#a-rebase-that-another-worker-ended)).

Before it takes the rebase lock, every rebase deletes the two `diff-update` locks of the branch, the incremental one and
the full one, when their holder is not an active worker, because a worker that stopped during the diff update of the
branch holds them and the rebase requests that diff update after it sets `NEED_REBASE`. The end of a stopped rebase
deletes them under the same condition, because a rebase holds the full one from the read of its diff until it ends.
`DiffLocker.get_cache_keys` gives the keys of the two locks.

Before that deletion, and before it reads the state of a rebase, a rebase refuses a branch whose staged schema
change has an apply that runs or that stopped (`StagedApplyGate.refuse_unfinished_apply`, which
`build_rebase_orchestrator` builds with the reader of active workers of the rebase). The refused rebase deletes no
lock and writes nothing: see [Refusals while an apply runs or after it
stopped](schema-change-apply.md#refusals-while-an-apply-runs-or-after-it-stopped).

`RebaseGate.read_state` tells whether a rebase runs. `build_rebase_gate` builds the gate with a
`StagedApplyStateReader` for that namespace:

- no rebase, when the branch holds no `rebase_started_at`;
- running, until `INFRAHUB_MERGE_FAILURE_GRACE_PERIOD_SECONDS` after `rebase_started_at`, and after that for as
  long as an active worker holds the rebase lock of the branch;
- stopped, after that period, when a worker that is not active holds the lock, or when no worker holds it.

### Requests refused while a rebase has not ended

- `BranchStatusChecker.check_needs_rebase_status` refuses a write on a `NEED_REBASE` branch that holds
  `rebase_started_at`, whether its rebase runs or stopped, with `BranchNeedsRebaseError` and the text `A rebase of
  branch '<name>' is running, or it stopped and Infrahub has not ended it yet. Send the request again once the rebase
  has ended.` A `NEED_REBASE` branch that holds no `rebase_started_at` keeps the text `Branch <name> must be rebased
  before any updates can be made`. The check reads the branch that the process has cached
  ([The limit of the write block](#the-limit-of-the-write-block)).
- `BranchRebase` refuses a branch whose rebase is running: `A rebase of branch '<name>' is running. Wait until the
  rebase task ends, then retry.` The rebase task reads the state again and raises the same error. A rebase that
  read no start time waits for the rebase lock, then reads the branch again from the database.
- `BranchRebase` refuses a branch on which the import of a repository has not finished, that is, a repository whose
  import verdict on the branch is `INCOMPLETE`. A failed import and a missing ref refuse no rebase. The check skips a
  branch in `NEED_REBASE`, because that status refuses the writes of an import, so only a rebase lets the user import
  again. Only the mutation checks this: the rebase task and the rebase of an upgrade do not. An import that starts
  after the check has its writes refused once the rebase sets `NEED_REBASE`.
- `BranchRebase` accepts a branch whose rebase stopped, because the rebase task ends the stopped rebase before it
  rebases the branch.
- `BranchDelete` refuses a branch that holds `rebase_started_at`, with the same text while the rebase runs, and
  after it stopped with `A rebase of branch '<name>' stopped before it ended. The next rebase of the branch ends the
  stopped rebase, and so does the merge watcher task, which runs each minute. Then retry.` The deletion would delete
  edges that the rebase, or the end of a stopped rebase, still writes. `RebaseGate.refuse_deletion` accepts one
  branch that holds `rebase_started_at`: a branch with the status `DELETING` whose rebase stopped. A rebase and
  `end_stopped_rebase` read the branch with `Branch.get_by_name`, which leaves out a `DELETING` branch, so nothing
  ends that rebase, and the deletion removes the branch with each edge of the branch.
- The deletion task (`delete_branch`) checks again, because a rebase can start after the request was accepted.
  `BranchDeletionGuard.hold` runs these steps, and the task deletes the branch inside it:
  1. `RebaseGate.refuse_deletion` raises the two errors of `BranchDelete`. The state of the rebase is read before
     the lock is taken, because the worker that holds the rebase lock reads as the worker of a running rebase.
  2. `RebaseLocker.lock` takes the rebase lock of the branch and reads the branch again, with a refresher that also
     reads a `DELETING` branch (`DeletionBranchRefresher`). A branch that another deletion removed in the meantime
     keeps its values, and the deletion then finds no branch to delete, as it did before this check existed.
  3. `RebaseGate.refuse_deletion_under_rebase_lock` raises the error of a stopped rebase when the branch now holds
     `rebase_started_at` and is not `DELETING`: a rebase started and stopped while the task waited for the lock.

  The task holds the lock until `BranchDeleteOrchestrator.delete` returns, so no rebase of the branch starts
  during the deletion. A rebase that waited for the lock then reads no branch and raises `BranchNotFoundError`.
  A refused task deletes nothing and fails with the `ValidationError` of the refusal.
- `BranchMerge`, `CoreProposedChangeMerge` and the update of a proposed change to `merged` refuse a source branch
  that holds `rebase_started_at`, whether its rebase runs or stopped: `A rebase of branch '<name>' is running, or it
  stopped and Infrahub has not ended it yet. Request the merge again once the rebase has ended.` The merge flow
  (`merge_branch`) reads the branch again under the global merge lock and raises `MergeRefusedError` with the same
  text, because a rebase can start after the request was accepted; the merge of a proposed change then sets the
  proposed change back to `open`. The merge checks once more when it saves `MERGING` under the global graph lock:
  the save keeps the status of a branch that holds `rebase_started_at`, so the merge raises the same
  `MergeRefusedError` before the graph merge, and its rollback lifts the write protection. The flow skips with no error any other branch that is not `OPEN`, and a proposed
  change whose merge is skipped becomes `merged`.

The mutations of this list read the branch from the database, not from the branches cached in the process.
`RebaseGate` raises each refusal of this list, and `core/rebase/refusals.py` holds the texts.

### What ends a stopped rebase

`RebaseLocker.lock` deletes a rebase lock whose holder is not an active worker, takes the lock and reads the
branch again. When the branch still holds `rebase_started_at`, the caller that holds the lock calls
`StoppedRebaseEnder.end`. A rebase that ends its own branch after an error holds the global graph lock already, so it
calls `StoppedRebaseEnder.end_under_graph_lock`. Both do the same to the branch:

- The rebase has an application that is `applied`: the ender finishes the rebase. It deletes the edges of the branch that
  ended at or before the rebase time, removes the stored start times, loads the stored schema of the branch into its
  process, and saves the hash of that schema with the status `OPEN`, or `NEED_UPGRADE_REBASE` when that is the status
  from before the rebase.
- The rebase has an application with another status: the ender rolls the rebase back, also when `branched_from` has
  moved and steps have run. The branch gets its data, its schema, its `branched_from` and its status from before the
  rebase. When a part of the rollback fails, the ender raises `RebaseNotEndedError` and the branch keeps
  `rebase_started_at`, so a later end rolls back what is left.
- The rebase has no application, because it applied no schema change, and `branched_from` is `rebase_started_at` or
  later: the ender finishes the rebase, with the schema hash that the branch holds.
- The rebase has no application, and `branched_from` is earlier than `rebase_started_at`: the ender sets the start times
  of the moved edges and the status back.

An application is the one of the stopped rebase when its time is not before `rebase_started_at`. The ender runs no
step. [Schema Changes at Rebase](schema-change-rebase.md#when-a-rebase-fails-or-stops) describes the parts of the
rollback.

Known limit: `_rebase_branch` submits the IPAM reconciliation, and its callers send the events and submit the
recomputes, the profile refreshes and the refresh of the diffs, only when `RebaseOrchestrator.rebase` returns. When a
worker stops after the application is `applied`, or after a rebase with no application moved the branch, another process
finishes the rebase and none of this work runs. `end_stopped_rebase` and the next rebase of the branch then log a
warning (`describe_work_left_out_of_finished_rebase`). That next rebase recomputes what the changes of the branch
affect, and not what the changes of the default branch that the stopped rebase brought in affect. When the worker stops
during this work, the branch is already `OPEN` and holds no `rebase_started_at`, so nothing ends the work or logs a warning.

The two comparisons with `rebase_started_at` hold because it is later than the `branched_from` from before the rebase,
and the rebase time is never earlier than it. Two workers can write `branched_from` and `rebase_started_at`,
each with its own clock, so `RebaseStateStartQuery` compares the two as times and writes nothing when the start time
is not later: the start of the rebase is then refused. The rebase time is the end
time of the diff of the branch, and a diff request that finds an update of that diff in progress returns the diff of
that update, which ends when that update started. `BranchDiffUpdateRequester` therefore requests the diff once more
when the first diff ends before `rebase_started_at`. When the second diff ends before it too, the rebase sets the
status back and raises a `ValidationError` that asks to rebase the branch again.

A stopped rebase is ended through that lock by:

- the next rebase of the branch, before it rebases (`RebaseOrchestrator.rebase`);
- the workflow `BRANCH_REBASE_END_STOPPED` (`end_stopped_rebase`, which calls `StoppedRebaseEnder.end_if_stopped`),
  which the `MERGE_WATCHER` workflow submits for each branch whose rebase stopped (`StoppedRebaseScanner`). The
  watcher runs each minute. The scan at the start of the API server does not look for stopped rebases. The scan
  reads the branches with `BranchGetRebaseStartedQuery`, which leaves out a branch with the status `DELETING`, so
  no task is submitted for a branch that is being deleted.

Known limit: the rebase lock is a key in the cache (`RedisLock` in `infrahub/lock.py`), and a rebase that still
runs does not write the key again once it is absent. When the cache loses its data while a rebase runs, that rebase
therefore reads as stopped once the grace period has passed, and the merge watcher ends it while its worker still
writes the branch. Every lock that the processes of Infrahub share is such a key, the global graph lock included,
so the same loss also lets a second merge or rebase take the global graph lock while the first one still runs.

### A rebase that another worker ended

A worker that misses its heartbeats can still run its rebase while another worker ends that rebase as a stopped one, and
a later rebase of the branch can start. `rebase_started_at` tells the first worker that its rebase has ended:

- `BranchedFromMover.move` and the statements that open a branch or set its status back write nothing when the database
  does not hold the start time of that rebase, and raise a `ValueError`.
- `MergeApplicationCompleteQuery` sets an application to `applied` only when its status is `running`, so an application
  that was rolled back stays `rolled_back`.
- `RebaseOrchestrator._end_failed_rebase` reads the branch. When the branch holds another start time or none, and its
  `branched_from` is not the rebase time, it ends nothing and raises `RebaseEndedByAnotherWorkerError`.
- `hold_lock` (`core/rebase/held_lock.py`) logs a warning when a lock of the rebase was lost before its release, so the
  result or the error of the rebase reaches the caller.

Known limit: the first worker can finish the write that it started before the rollback, and nothing undoes that write.

### The rebase of an upgrade

`infrahub upgrade --rebase-branches` writes a heartbeat while it rebases the branches, so that a worker that runs
reads the command as active. Without it, `StoppedRebaseScanner` reads a rebase of the command as stopped once the
grace period of the settings has passed, and `end_stopped_rebase` ends that rebase while the command still runs it,
after it deletes the global graph lock and the global schema lock that the command holds while it moves and migrates
its branch.

- `cli/upgrade.py::build_rebase_heartbeat` builds a `WorkerHeartbeat` thread with a `CommandHeartbeatWriter`, and
  `upgrade_cmd` calls it. `cli/db.py::trigger_rebase_branches` rebases the branches inside
  `WorkerHeartbeat.beating()`, which starts the thread before the first branch, waits until the first heartbeat is
  written, and stops the thread after the last branch, with or without an error.
- The writer sets the key `workers:command:active:{WORKER_IDENTITY}` every 5 seconds, with an expiry of 15 seconds.
  `WORKER_IDENTITY` is the worker ID in the token of each lock that the process takes.
- `WorkerHeartbeatReader.list_active_worker_ids` returns the ID of the command with the IDs of the active workers.
  A worker therefore reads a rebase of the command as running, keeps the locks of the command and waits for them.
- `WorkerHeartbeatReader.list_workers` and `list_workers_with_schema_hash` do not return the command, because the
  key has no `:worker:` part. The command stores no schema hash, and `wait_for_schema_to_converge` and the `InfrahubStatus` query compare the schema
  hashes of the active workers of that list: a command in the list would keep them from ever being equal.
- The command does not delete the key when it ends. A lock that the command leaves is left by a process that was
  stopped, which cannot delete the key either, so a worker reads the command as active for up to 15 seconds after
  its last heartbeat in both cases. So does a second run of the command: started within those 15 seconds, it
  refuses the branch that the stopped command was rebasing, and it waits for a global lock that the stopped command
  still holds, because a rebase checks the holder of the global locks once, before it waits for them.
- When no heartbeat is written within 15 seconds of the start (`FIRST_BEAT_TIMEOUT_SECONDS`), the command rebases no
  branch: it prints a line that says so and that ends with `FAILED`, and raises `typer.Exit(1)`, so the task history
  cleanup of Step 7/7 does not run. Each branch keeps `NEED_UPGRADE_REBASE`, and a second run of the command rebases
  the branches. Without this stop, a worker would read each rebase of the command as stopped.
- A branch whose rebase is refused or rolled back is printed as `FAILED`, and the command still ends with exit code 0.
  When a rebase raises another error, could not be ended, or is followed by a graph migration that fails, which does
  not undo the rebase, the command prints the traceback, rebases the next
  branches, then raises `typer.Exit(1)`, so Step 7/7 does not run.
- Each write that fails is logged as `Heartbeat refresh failed` on the `infrahub` logger, which the command shows
  with `--verbose`, and the thread tries again. A worker reads the command as not active once 15 seconds have passed
  since the last write.
- A worker of a version that does not read this key reads the command as not active. Stop such a worker before the
  command: its `clean-up-deadlocks` task deletes a lock that the command has held for longer than
  `INFRAHUB_CACHE_CLEAN_UP_DEADLOCKS_INTERVAL_MINS`.

The command rebases a branch with `rebase_branch_during_upgrade`. Its process has no worker component, so the flow
reads the active workers with `WorkerHeartbeatReader` (`services/component.py`), which needs the cache only and which
`InfrahubComponent.list_active_worker_ids` calls. The flow gives the state reader a grace period of 0
(`UPGRADE_REBASE_GRACE_PERIOD_SECONDS`):

- With every worker stopped, no worker is active. The rebase ends a rebase of the branch that has not ended, whatever
  its start time and whatever worker holds the rebase lock, and it deletes the rebase lock, the global graph lock,
  the global schema lock and the two `diff-update` locks of the branch of any holder.
- While a worker is active, the rebase keeps the locks of that worker and waits for them. It refuses a branch whose
  rebase lock that worker holds while the branch holds `rebase_started_at`, with the error of a running rebase, and
  `trigger_rebase_branches` prints the branch as `FAILED` and rebases the next branch.
- The heartbeat key of a worker expires 15 seconds after the worker last wrote it. A worker that stopped is active
  until then, so the rebase of its branch is refused as running during that time.
- The grace period can be 0 because the holder of the rebase lock alone tells whether a rebase runs: a rebase sets
  `rebase_started_at` after it takes the rebase lock, and clears it before it releases the lock. The grace period of
  the settings also covers a worker that runs while its heartbeat key is absent, for example after three writes of
  the key failed: its rebase reads as running for that period after it started. With 0, the rebase of an upgrade
  reads such a rebase as stopped.

### The limit of the write block

The status check reads the branch that the process has cached, and each process learns a new status from a message
or from its own refresh of the branches, which `InfrahubScheduler` runs every 15 minutes:

- The worker that runs a rebase sends `RefreshRegistryBranches` after it sets `NEED_REBASE`. An API server that has
  not handled the message yet accepts a write on the branch. The move of the edges leaves an edge that starts at or
  after the rebase time as it is.
- The same worker sends `RefreshRegistryBranches` again when the rebase ends, with or without an error
  (`RebaseOrchestrator.rebase`): after the status is set back, after the rollback, and after the branch is `OPEN`.
  Until an API server has handled this message, it keeps `NEED_REBASE` for the branch and refuses a write on it. An
  error of this second message is logged and not raised, and each other process then reads the status at its next
  refresh of the branches.
- A rebase that succeeds also sends `RefreshRegistryRebasedBranch` with its `BranchRebasedEvent`, at the end of the
  rebase task.
- `end_stopped_rebase` sends `RefreshRegistryBranches` once it has ended a stopped rebase.
- A rebase with `send_events=False`, which is how the upgrade rebases a branch, sends none of these messages.

The handler of both messages calls `refresh_branches`, which replaces the cached copy of each branch whose stored
values differ from the cached ones.

## BranchStatusChecker

`backend/infrahub/branch/status_checker.py`

A single class that centralises the status checks. Use this instead of checking `branch.status` inline.

```python
from infrahub.branch.status_checker import BranchStatusChecker

checker = BranchStatusChecker(db=db, merge_write_blocker=merge_write_blocker)
checker.check_merge_status(branch)        # raises BranchAlreadyMergedError if MERGED
checker.check_needs_rebase_status(branch) # raises BranchNeedsRebaseError if NEED_REBASE
await checker.check_merging_status(branch) # raises MergeInProgressError if blocked by a merge
await checker.check(branch)               # runs all three checks
```

Call `check()` when all statuses must be blocked (e.g., REST endpoints). Call individual methods when one status needs a carve-out (e.g., ProposedChangeCreate is allowed on NEED_REBASE but not MERGED).

`check_branch_creation(branch_name)` is the check of a branch creation, described under [Branch creation during a merge](#branch-creation-during-a-merge).

## Write protection during merge

`backend/infrahub/core/merge/write_blocker.py`

While a merge runs, writes are blocked on two branches: the **source branch** (it is heading to `MERGED`) and the **default branch** (the merge target — the block is transient and lifts when the merge completes). Other branches stay writable.

The gate is driven by `MergeWriteBlocker`, which manages the shared `merge:protected` cache key with value `"{branch}::{state}"` (`MergeProtectionState.MERGING` or `MERGE_FAILED`). The merge sets the key before any graph write (`MergeStartGate.block_writes`), deletes it when the merge completes or rolls back, and sets it to `MERGE_FAILED` when its rollback does not complete. Every worker sees the same state with a single cache lookup per top-level mutation.

`check_merging_status()` reads the key and raises when the write target is the merging branch or the default branch. The key's state decides which error: a `MERGING` key raises the transient, retryable `MergeInProgressError` (code `MERGE_IN_PROGRESS`), while a `MERGE_FAILED` key raises the durable `MergeRecoveryRequiredError` (code `MERGE_RECOVERY_REQUIRED`, HTTP 423) whose message directs an administrator to run `infrahub recover`. `MergeRecoveryRequiredError` is a sibling of `MergeInProgressError`, not a subclass, so the error-catalogue resolver cannot collapse it onto the retryable code. If the cache is unreachable, it falls back to the durable branch status in the database (`_get_merge_protection_from_db`): a branch whose merge failed comes first, then a branch being merged, each the first by name. So a cache outage only blocks writes when a merge is genuinely in progress or failed.

## Branch creation during a merge

`BranchCreate` is in the middleware's allowlist during a merge, but `BranchStatusChecker.check_branch_creation` refuses it while the merge protection is set, whether or not the merge applies schema changes. The refusal is `MergeInProgressError` for a merge in progress and `MergeRecoveryRequiredError` for a failed merge. When the cache lookup fails, it reads the durable statuses and refuses while a branch is `MERGING` or `MERGE_FAILED`.

The mutation checks before it submits the workflow, and `BranchCreator.create` checks again under the distributed shared lock `merge_branch_create` (`MERGE_BRANCH_CREATE_LOCK_NAME`), which it holds in shared mode until the branch is written. `MergeStartGate` takes that lock in exclusive mode while it sets the protection, so no merge sets its protection between the check of a creation and its write of the branch, and creations do not wait for each other.

## Enforcement Points

### 1. GraphQL Middleware (catch-all)

`backend/infrahub/graphql/middleware.py`

The primary gate. Intercepts every incoming mutation before it reaches the resolver.

```python
ALLOWED_MUTATIONS_ON_NEED_REBASE_BRANCH = [
    "BranchRebase",
    "BranchDelete",
    "BranchCreate",
    "ProposedChangeCreate",
    "SchemaChangeBeforeMergeResultCalculate",
    "SchemaChangeStagedDiscard",
]
ALLOWED_MUTATIONS_ON_MERGED_BRANCH = ["BranchDelete"]
ALLOWED_MUTATIONS_DURING_MERGE = [
    "BranchCreate",
    "BranchDelete",
    "SchemaChangeBeforeMergeResultCalculate",
    "SchemaChangeStagedDiscard",
]
```

`SchemaChangeBeforeMergeResultCalculate` can run checks on a branch that needs a rebase and returns
the merge task when available on a branch that is merging.
The branches on which the mutations of a staged schema change are refused are described with each
mutation in [Staged Schema Changes](schema-change-staging.md#staging) and [Applying a Staged Schema
Change](schema-change-apply.md#the-request).

`raise_on_mutation_for_branch_status` checks the allowlists on every top-level mutation field (the merge-protection cache key is read once per mutation, not once per resolved field). Add new mutations to the appropriate allowlist if they must be permitted on restricted branches. `BranchDelete` is allowed during a merge but verifies itself that it is not deleting the merging branch. `SchemaChangeStagedDiscard` is in two lists because it deletes only the records of a staged schema change ([Staged Schema Changes](schema-change-staging.md#discarding)).

### 2. Per-Mutation Guards (defence-in-depth)

Some mutations need explicit status checks beyond the middleware for richer error messages or REST-path coverage:

| File | Mutation | Check |
|------|----------|-------|
| `graphql/mutations/branch.py` | `BranchMerge` | Rejects a `NEED_UPGRADE_REBASE`, `MERGED` or `MERGING` source, and a source whose rebase runs or stopped ([Requests refused while a rebase has not ended](#requests-refused-while-a-rebase-has-not-ended)); rejects new merges/rebases while any merge is in progress; rejects a source that holds a staged schema change, with no override, which is not a branch status ([Applying a Staged Schema Change](schema-change-apply.md#requests-refused-while-a-schema-change-is-staged)) |
| `graphql/mutations/branch.py` | `BranchCreate` | `check_branch_creation`, before the workflow is submitted |
| `graphql/mutations/branch.py` | `BranchDelete` | Rejects deleting a `MERGE_FAILED` branch until recovery, enforced against the branch's durable status in the database so it holds regardless of which branch the request targets and even after the volatile write-protection cache key has been dropped; also rejects deleting the branch currently being merged, a branch whose staged schema change has an apply that runs or that stopped, because the deletion would delete the record its recovery reads, and a branch whose rebase runs or stopped ([Requests refused while a rebase has not ended](#requests-refused-while-a-rebase-has-not-ended)) |
| `graphql/mutations/branch.py` | `BranchRebase` | Rejects a `MERGED` or `MERGING` branch, a branch whose staged schema change has an apply that runs or that stopped, because a rebase would change the edges that the recovery of the apply rolls back ([Applying a Staged Schema Change](schema-change-apply.md#refusals-while-an-apply-runs-or-after-it-stopped)), a branch whose rebase is running, and a branch on which the import of a repository has not finished |
| `graphql/mutations/proposed_change.py` | `ProposedChangeCreate` | Rejects `MERGED` source branch |
| `graphql/mutations/proposed_change.py` | `ProposedChangeRequestRunCheck` | Rejects a proposed change whose source branch is `MERGE_FAILED`, enforced against the branch's durable status in the database so it holds regardless of which branch the request targets |
| `graphql/mutations/schema_change.py` | `SchemaChangeStagedImpactCalculate`, `SchemaChangeStagedApply`, `SchemaChangeStagedDiscard` | Reject a branch whose staged schema change has an apply that runs or that stopped; this is not a branch status ([Applying a Staged Schema Change](schema-change-apply.md#refusals-while-an-apply-runs-or-after-it-stopped)). The middleware refuses the branch statuses that block writes; the apply task calls `BranchStatusChecker.check` under its locks |

### 3. REST API Endpoints

`backend/infrahub/api/schema.py` and `backend/infrahub/api/artifact.py` call `BranchStatusChecker().check(branch)` and raise `ValidationError` (HTTP 422) for both `MERGED` and `NEED_REBASE` branches. `POST /api/schema/stage` also answers 422 while an apply of the staged schema change of the branch runs, and after one stopped.

### 4. Permission System

`backend/infrahub/permissions/report.py` — `get_permission_report()` returns `DENY` for `create`, `update`, and `delete` actions when `branch.status` is `MERGED` or `NEED_REBASE`. This propagates the constraint to the UI via the permissions API so action buttons are disabled before the user attempts the mutation.

Exception: Branch delete is handled by the middleware allowlist, not by the permission system, so the permission report does not auto-deny delete on Branch objects.

## Status Transition in the merge

`backend/infrahub/core/merge/orchestrator.py`

Setting `MERGED` is the point of no return of the merge flow. It comes only after the graph merge, the steps of the schema changes, their final check and the copies of the schema changes on the default branch succeed ([Schema Changes at Merge](schema-change-merge.md)). If any of them fails, the merge rolls back and, when the rollback completes, the branch returns to `OPEN`. Diff finalization runs next and only logs a failure, so the branch still becomes `MERGED`. The repository merge runs after `MERGED`, as a follow-up, so a Git merge that fails leaves the branch merged in Infrahub and not in Git: see [Git Integration](git-integration.md#two-checks-keep-a-merge-on-the-commits-the-graph-imported).

After setting `MERGED`, the flow triggers `BRANCH_CANCEL_PROPOSED_CHANGES` to cancel any open proposed changes that reference the merged branch as their source.

A merge that cannot go ahead for a reason the user can clear raises a `ValidationError` subclass registered with `@suppress_traceback_in_logs` (`backend/infrahub/log.py`): `MergeRefusedError`, `MergeSchemaChangesRefusedError`, `MergeRepositoryImportError`, `RepositoryNotSynchronizedError`, `RepositoryCredentialsRefusedError`, `MergeConflictsUnresolvedError` and `MergeConstraintsViolatedError`. The task log then shows the refusal message in the `Finished in state Failed(...)` line, with no traceback.

- Raised before the merge start is recorded, so the branch stays `OPEN`: the repository refusals, the `MergeRefusedError` of a merge started while another merge holds the write protection, and the `MergeRefusedError` of a merge whose source branch holds the start time of a rebase.
- Raised by the checks of the graph merge, after the branch is set to `MERGING`; the rollback returns it to `OPEN`:
  - `MergeSchemaChangesRefusedError`, a `MergeRefusedError` subclass, when the schema changes of the branch refuse the merge;
  - the conflict refusal of the diff: for a merge without a proposed change, `MergeRefusedError` (`Branch <name> contains conflicts with the default branch. ...`) for any conflict, resolved or not; for the merge of a proposed change, `MergeConflictsUnresolvedError` for a conflict without a selected branch or that cannot be resolved. It runs after the plan of the schema changes, so a refused plan gives its own error first;
  - `MergeConstraintsViolatedError`.

The filter matches the exact type, so a new refusal needs a registered type of its own, or raises `MergeRefusedError`; a plain `ValidationError` keeps its traceback. A merge refused because the merge of another branch failed and needs recovery raises `MergeRecoveryRequiredError`, which is not registered, so its traceback stays in the log. The proposed change merge returns the refusal message in its failed state, including for `MergeConstraintsViolatedError`.

## Adding a New Status Check

If a new endpoint or mutation must respect branch status:

1. Import `BranchStatusChecker` and call `check()` or a specific method.
2. If it's a GraphQL mutation that should be allowed on a restricted branch, add it to the appropriate `ALLOWED_MUTATIONS_*` constant in `middleware.py`.
3. Add a component test in `backend/tests/component/branch/test_status_checker.py` and a functional test for the specific endpoint (see `backend/tests/functional/merge/test_merge_in_progress_block.py`).

## See Also

- [architecture.md](architecture.md) — Overall backend structure
- [mutations.md](mutations.md) — GraphQL mutation dispatch flow
- [merge-failure-recovery.md](merge-failure-recovery.md) — Recovering a failed merge and lifting the `MERGING`/`MERGE_FAILED` write block
- [testing.md](testing.md) — Test infrastructure patterns

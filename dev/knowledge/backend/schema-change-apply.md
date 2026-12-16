# Applying a Staged Schema Change

> Part of: `dev/knowledge/backend/` | Related: [schema-change-staging.md](schema-change-staging.md), [schema-changes.md](schema-changes.md), [branch-status.md](branch-status.md), [merge-failure-recovery.md](merge-failure-recovery.md)

The apply of a staged schema change updates the schema of its branch with the stored operations,
runs their migrations, and gives the schema change the next version of the branch, as a schema load
does. It calculates the impact again first, and is refused when the impact holds an invalid
operation, a schema error, a step that the planner refuses, or a validation that did not pass. How a
schema change is staged and how its impact is calculated is in [Staged Schema
Changes](schema-change-staging.md). The code is in `backend/infrahub/core/schema_change/staging/`.

## The request

The mutation `SchemaChangeStagedApply` takes `schema_change_id`, the ID of the staged schema change
that the user reviewed, submits the flow `schema-change-staged-apply` with the branch and that ID,
and returns its task. It needs `manage_schema`, and is in no allowlist of [the GraphQL
middleware](branch-status.md#1-graphql-middleware-catch-all), so the middleware refuses it on a
merged branch, on a branch that needs a rebase, while a merge runs, and while the branch is
`APPLYING` or `APPLY_FAILED`; the mutation runs no branch check of its own. It then raises the
refusal that `staging/apply_gate.py::StagedApplyGate.check_reviewed` returns, in this order:
`StagedSchemaChangeNotFoundError` when the branch holds no staged schema change,
`StagedSchemaChangeApplyUnfinishedError` while an apply runs and after an apply stopped ([the states
that refuse it](#refusals-while-an-apply-runs-or-after-it-stopped)), and
`StagedSchemaChangeReplacedError` (409) when the branch stages another schema change than the one of
the ID, because a new staging replaces the staged schema change and the apply would otherwise apply
a change that its user did not review. The mutation writes no record: the flow creates the application of the apply, and checks the ID again, because a
staging can replace the schema change between the mutation and the flow. The submission tags the
run with the branch (`WorkflowTag.BRANCH`), as the submission of a calculation does, and the run is
named "Apply the staged schema change", without the branch.

The flow raises `StagedSchemaChangeNotAppliedError` for every apply that the applier returns as not
applied: a refusal, or a failure that it records without an error to raise, such as an impact that
could not be calculated or an application that ended before the update. The task then fails with the
text of the refusal or of the failure. An error that the calculation or the update raises fails the
task with that error.

## The steps of an apply

- Before it waits for the locks, the apply runs
  `staging/apply_admission.py::StagedApplyAdmission.check_before_locks`, which returns the refusal
  of `StagedApplyGate.check_reviewed`, the check that the mutation runs, with the same texts in the
  same order. This read keeps a second apply from waiting behind the lock of a worker that stopped.
- Under the locks, `StagedApplyAdmission.admit` reads the branch from the database and refuses it
  when it is still `APPLYING`: the apply holds the apply lock of the branch, so that status was left
  by an apply whose worker stopped, and the text names `infrahub recover apply <branch> --force`. It
  refuses a branch that is `APPLY_FAILED` with the text that names `infrahub recover apply <branch>`.
  It then refuses a branch that `BranchStatusChecker.check` refuses, refreshes the registry of the
  worker with the stored schema of the branch, and runs `StagedApplyGate.check_reviewed` again.
  Under the apply lock no other apply runs, so a `running` application found there is one that an
  earlier apply left, and it is refused with the text of `LEFT_RUNNING`.
- These refusals write no record, so the task fails with their text and the staged schema change
  gets no step. The text of a replaced schema change is the one of the 409 of the mutation: read the
  staged schema change of the branch again and review it before you apply or discard it.
- After these checks, the apply sets the branch to `APPLYING` with its write block ([The branch
  status and the write block of an apply](#the-branch-status-and-the-write-block-of-an-apply)).
- The application of the apply is created `running` before the impact is calculated, with the
  `schema_changed_at` of the branch before the apply. Its step holds the time the apply started.
  While the application is `running`, the discard, a new staging, and the replacement of the impact
  by a recalculation write nothing. The schema change stays `staged` until the apply succeeds.
- The apply replaces the impact and calculates it in the same process, with the calculator of [How
  the impact is calculated](schema-change-staging.md#how-the-impact-is-calculated). An invalid
  schema change, a step that the planner refuses, and a validation that did not pass set the
  application to `refused` with a text that names each one and the number of its failing nodes
  (`staging/apply_planner.py::build_apply_refusal_text`). The text holds no value of a node.
- After the calculation, the apply takes a second timestamp, and writes it on the step of the
  application in a statement that commits before the update. A node that is created on the branch
  during the calculation is then older than the update, so the migrations change it, and a recovery
  that rolls back the writes at the timestamp of the step finds the writes of the update. When the
  application is no longer `running`, the statement writes nothing and the apply fails with
  `SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR` without an update.
- The update runs through `SchemaUpdateCoordinator.execute` with the candidate of the planned step,
  at the second timestamp. The next version of the branch is read before the update, and the schema
  lock keeps it unchanged. The completion of the records is the final step of the update, so a
  completion that fails rolls the schema and the data back. It gives the schema change that version,
  sets `applied_at` to the second timestamp, and deletes the impact.
- When the update raises, the coordinator rolls back the writes at the second timestamp and restores
  the schema of the registry. When that rollback completes, the coordinator raises the error of the
  update: the apply sets the application to `failed` with the text of the error, which closes the
  migration records of the step, and raises the error again. The schema change stays `staged`, with
  the impact that the apply calculated.
- When the rollback raises, the coordinator raises `SchemaUpdateRollbackError`, because the writes of
  the update may still be on the branch. The apply then sets the branch to `APPLY_FAILED` before it
  releases its locks, leaves the application `running` and its migration records as they are, and
  raises the error. The branch stays blocked until `infrahub recover apply` rolls the writes back.
- A cancellation while the application is written does not stop the write, and then sets the
  application to `failed`. Once the update starts, a cancellation does not stop it or the events
  after it, as for [a load](schema-change-recording.md#how-a-load-records-its-schema-change). A
  cancellation during the calculation sets the application to `failed`, because an application left
  `running` reads as an apply whose worker stopped, and the calculator sets the impact to `failed`
  with `SCHEMA_CHANGE_STAGED_IMPACT_CANCELLED_ERROR`. A worker that stops leaves the application
  `running` and the branch `APPLYING`.
- When the apply ends, applied, refused, or failed with a rollback that completed, it gives the
  branch back its status from before the apply and lifts the write block. An applied apply does so
  before it sends its events, because their triggers can write on the branch.
- After the update, the worker refreshes its cached branch and schema hash, sends
  `SchemaChangeAppliedEvent`, then sends `SchemaUpdatedEvent` as its child. The meta of the child is
  built before the applied event is sent, because building it sets `has_children` on the parent. A
  refused or failed apply sends no event.

## The locks of an apply

- The apply holds three locks until it ends, in this order: the impact lock of the branch
  (`SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE`), the apply lock of the branch
  (`SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE`), then the global schema lock. A calculation of the
  impact holds the impact lock, then waits for the local schema lock when it reloads the schema, so
  an apply that took the schema lock first and then waited for the impact lock would never end. The
  calculation that the apply runs enters the impact lock that the apply holds. The schema lock keeps
  a schema load from changing the schema of the branch between the calculation and the update.
- The branch status `APPLYING` shows that an apply runs or that its worker stopped. The apply lock
  has no time to live, because the worker named in its token is what tells the two apart, for the
  detection, the recovery and the refusals, which all read the lock through
  `staging/apply_lock_reader.py::StagedApplyLockReader`. The lock
  cleanup task (`locks/tasks.py::clean_up_deadlocks`) still deletes the lock when the worker named
  in it is not active and the worker asked for the lock more than 15 minutes ago.
  The apply asks for the impact lock with the time to live and the renewal of a calculation
  (`SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS`, `renew=True`), because the lock registry raises
  `ValueError` when one lock is asked for with another time to live or renewal. A Redis lock is
  renewed while the apply holds it ([the lock of a
  calculation](schema-change-staging.md#how-the-impact-is-calculated)), so its time to live only
  releases the lock of a worker that stopped. A local lock has no time to live.

## Refusals while an apply runs or after it stopped

Staging, `SchemaChangeStagedImpactCalculate` and `SchemaChangeStagedDiscard` call
`staging/apply_gate.py::StagedApplyGate.refuse_unfinished_apply`; `SchemaChangeStagedApply` and the
apply task call `StagedApplyGate.check_reviewed`. Both read the staged schema change of the branch
and the state of its apply, and refuse with `StagedSchemaChangeApplyUnfinishedError` (422) and the
text of `staging/apply_state.py::describe_unfinished_apply`. The gate reads the status of the branch
from the database, and the apply lock through `StagedApplyLockReader`; it never waits for the apply
lock. The lock reader finds a lock left by a stopped worker when the worker named in its token is
not active and asked for the lock more than the grace period ago; a token that holds no readable
time is held. The state is read even when no application is `running`, because a worker that
stopped before it started an application, or after it ended one, leaves the apply lock held:

| State | When | The text names |
| --- | --- | --- |
| `NONE` | No application is `running`, the branch is not `APPLY_FAILED`, and no worker holds the apply lock | Nothing; the request goes on |
| `RUNNING` | The application of an apply is `running` and started less than the grace period ago; or the apply lock is held, and not left by a stopped worker | The wait for the task "Apply the staged schema change" of the branch |
| `STOPPED` | The branch is `APPLY_FAILED` in the database; or the application is `running`, it started more than the grace period ago, and a stopped worker left the apply lock | `infrahub recover apply <branch>` |
| `STOPPED_WITHOUT_LOCK` | The application is `running`, it started more than the grace period ago, and the apply lock is absent or its token names no worker | `infrahub recover apply <branch> --force` |
| `LOCK_LEFT` | No application is `running`, and a stopped worker left the apply lock | The wait for the lock cleanup task, or `infrahub recover apply <branch>` |
| `LEFT_RUNNING` | The task that reads holds the apply lock (`InfrahubLock.is_held_by_current_task`) and finds a `running` application; it reads neither the lock nor the workers | `infrahub recover apply <branch> --force` |

The grace period is `INFRAHUB_MERGE_FAILURE_GRACE_PERIOD_SECONDS`, as for [the detection of a failed
merge](branch-status.md#failed-merge-detection). The four requests are also refused by [the write
block](#the-branch-status-and-the-write-block-of-an-apply) while the branch is `APPLYING` or
`APPLY_FAILED`, the discard included: the staging route through `BranchStatusChecker.check`, and
the three mutations through [the GraphQL
middleware](branch-status.md#1-graphql-middleware-catch-all), which lets only `BranchDelete`
through during an apply.

The write of a recalculation or a discard writes nothing when it finds a `running` application, so
the request reads the staged schema change and the state of its apply once more, and chooses its
answer from that read. When no apply runs or stopped by then and the same schema change is staged,
the apply that the write found has ended, and the request raises
`SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR`, which tells the user to retry. A
recalculation whose read finds another staged schema change raises
`StagedSchemaChangeReplacedDuringRecalculationError` (409), which tells the user to recalculate
again (`staging/recalculator.py::StagedImpactRecalculator`). The write of a staging runs under the
global schema lock, after the gate refused a running application under that lock, so its own
condition on a `running` application is a backstop: it refuses with the text of `RUNNING`.

## The branch status and the write block of an apply

The apply follows [the failure pattern of a merge](merge-failure-recovery.md):

- The branch is `APPLYING` while the apply runs, and `APPLY_FAILED` when the rollback of the update
  did not complete or the worker of the apply stopped
  ([BranchStatus](branch-status.md#branchstatus-enum)).
- `staging/apply_branch_status.py::StoredStagedApplyBranchStatusWriter` writes the status and the
  write block together. Outside a transaction, a save of the status that Neo4j rejects with a
  transient error runs again. `mark_applying` and `mark_apply_failed` set the cache key of the block, then
  save the status; `reopen` saves the status, then deletes the key. The key is
  `schema_change:apply_protected:<branch>` (`staging/apply_write_blocker.py::StagedApplyWriteBlocker`).
- While the key is set, `BranchStatusChecker.check_applying_status` refuses every write on the
  branch, data changes included, and every schema load, Git sync and merge of the branch, forced or
  not ([Write protection during the apply](branch-status.md#write-protection-during-the-apply-of-a-staged-schema-change)).
  The load route and the dropdown and enum mutations refuse before they wait for the global schema
  lock, so a request does not wait behind the lock of a worker that stopped. Users wait for the
  apply instead of writing data against a schema that is only partly applied, and a recovery then
  rolls back only the writes of the apply.
- The merge and the rebase also read the stored status of the source or rebased branch and of the
  default branch once they hold the global graph lock, which includes the global schema lock that
  the apply holds. An apply that ended `APPLY_FAILED` while they waited for the lock refuses them
  before their first write, even when its write block is gone.

## Detection of a stopped apply

`staging/apply_failure_identifier.py::StagedApplyFailureIdentifier.scan` runs from the workflow
`staged-apply-watcher` (`STAGED_APPLY_WATCHER`, `tasks/staged_apply_watcher.py`, every minute,
single-flighted with `CANCEL_NEW`) and once when the API server starts, after the detection of a
failed merge, as a best effort that does not stop the start.

- For each branch that is `APPLYING`, it reads the apply lock of the branch through
  `StagedApplyLockReader`, which lists the active workers once for every branch. When a worker that
  is not active holds it, and the grace period after the worker asked for the lock has passed, it sets
  the branch to `APPLY_FAILED` and logs `schema_change.staged_apply.failure.detected`. The grace
  period counts from the time in the lock token, because no renewal changes it.
- A branch whose apply lock is absent is not flagged, because a cache flush during a running apply
  looks the same. An operator recovers it with `--force`.
- It then sets the write-block key of each `APPLYING` or `APPLY_FAILED` branch that lacks the key of
  its status, and deletes a key whose branch has neither status, unless an active worker holds the
  apply lock of that branch or asked for it less than the grace period ago, because an apply sets
  the key before it saves the status.

Known limit: the lock cleanup task also runs every minute and deletes the apply lock of a worker
that is not active once the worker asked for it more than 15 minutes ago. For an apply that ran
longer than that, the cleanup can delete the lock before the detection reads it. The branch then
stays `APPLYING` with its writes blocked, and the operator passes `--force`.

## Recovery of a failed or stopped apply

`infrahub recover apply [BRANCH] [--yes] [--force]` (`cli/recover.py`) runs
`staging/apply_recoverer.py::StagedApplyRecoverer`. It reuses the components of [the recovery of a
failed merge](merge-failure-recovery.md#the-shape-of-recovery): `GraphRollbacker`,
`DestinationSchemaRealigner` and `StaleLockCleaner`.

- It finds each branch that needs a recovery, for the branch given or for every branch:
  - a branch that is `APPLY_FAILED`, without `--force`;
  - a branch that is still `APPLYING` when a worker that is not active holds its apply lock and the
    grace period has passed. When the apply lock is absent, it is refused without `--force`
    (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR`); when an active worker holds the lock,
    or the grace period has not passed, it is skipped;
  - a branch with neither status whose apply lock is held by a worker that is not active, past the
    grace period. Without a branch, it finds them by listing the keys of the apply locks.
- A branch whose running application has a migration record `running` is refused without
  `--force` (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_RUNNING_ERROR`), because a worker may
  still write for it. A worker that stops during a migration leaves its record `running`, so the
  text tells the operator to check that every task `Apply schema migrations` of the branch ended,
  then to run the recovery with `--force`, which recovers the apply and sets that record to
  `failed`. No code asks Prefect whether those tasks ended. A `waiting` record refuses nothing: the
  recovery sets the step to `failed` before it rolls back, so a migration flow that a task worker
  starts later writes nothing. A migration runs only once its record is `running`, because a failed
  write of `running` stops the flow ([How a load records its schema
  change](schema-change-recording.md#how-a-load-records-its-schema-change)), so the recovery sees
  every migration that may write.
- Each report names its action (`StagedApplyRecoveryAction`): `ROLLBACK` for a blocked branch with a
  `running` application, `REOPEN` for a blocked branch without one, and `LOCK_CLEARING` for a branch
  that is not blocked.
- The command prints the preview, which writes nothing, and asks for confirmation unless `--yes`. It
  then recovers only the branches that the preview listed as recoverable, so an apply that stops
  between the preview and the confirmation is left for the next run. It prints one line for each
  branch, and exits with status 1 when the confirmation is declined or a branch is refused or not
  recovered.
- Each branch is recovered on its own, in this order:
  1. It sets a branch that is still `APPLYING` to `APPLY_FAILED`, so a run that stops part way
     leaves a branch that the next run recovers without `--force`.
  2. When an application is `running`, it calls `fail_stopped_apply_step`, which sets the step to
     `failed` in one statement unless a migration record of the step is `running`, and leaves the
     application `running`, so a run that stops after it finds the apply again. With `--force`, a
     `running` record does not stop the statement, which sets that record to `failed` too, with the
     error added to its errors, so a run that stops after it is not refused by the record. A
     migration flow that starts after that statement finds the step `failed` and writes nothing. A
     `running` record found by the statement without `--force` refuses the recovery with the text
     of the check above; an application that is no longer `running` refuses it with
     `SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR`, because another run of the
     recovery or the worker of the apply ended it, and the recovery rolls back nothing. Both
     refusals leave the branch `APPLY_FAILED`.
  3. It rolls back the writes at the `at` of the step on the branch with
     `RollbackScope.AT_TIMESTAMP`, restores the schema hash with `branch_schema_changed_at`, as the
     realignment after a merge does ([Destination schema
     metadata](merge-failure-recovery.md#destination-schema-metadata)), then calls
     `mark_staged_failed` with `SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR`. The schema change stays
     `staged`.
  4. It clears the locks: the impact lock, the apply lock of the branch and the global schema lock
     when a worker that is not active holds them. The active workers are listed once for the
     branches that the run recovers. With `--force` it also deletes the apply lock and the global
     schema lock when their token names no worker; they have no time to live, and the impact lock
     ends with its own.
  5. It sets the branch to `OPEN` and deletes its write-block key.
  A `LOCK_CLEARING` recovery runs step 4 only, without `--force`.
- The rollback and the restore of the schema hash run again after a transient database error,
  because the rollback is resumable and the restore reads the branch again; the statements of the
  repository and the saves of the branch status do the same ([The repository and the
  reader](schema-changes.md#the-repository-and-the-reader)). The other reads of the branch do not.
- A step that raises ends the recovery of that branch with a failure that names the step and the
  error (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_STEP_FAILED_ERROR`); the branch stays `APPLY_FAILED`,
  so the next run finds it again without `--force`, and the next branch is still recovered. When
  `mark_staged_failed` writes nothing, because the apply ended during the rollback, the recovery
  reports a failure (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR`), which tells
  the operator to check the schema of the branch and the status of the schema change, and leaves the
  branch `APPLY_FAILED`.
- A second run finds no blocked branch and no lock of a stopped worker, and reports that there is
  nothing to recover.

## Requests refused while a schema change is staged

While a branch holds a staged schema change, a merge of the branch is refused, with no argument
that overrides the refusal, and a change to its schema is refused unless the request passes
`force`, so the staged change is not applied to a schema it was not calculated on. The user applies
or discards the staged change, then merges. `staging/guard.py::StagedSchemaChangeGuard` raises
`StagedSchemaChangeRefusedError` (422) with one text per action, held as constants in
`core/schema_change/constants.py`. Each text names the branch only, because the refused user may
not be allowed to view the staged change. A request that passes `force` does not call the guard,
and leaves the change staged.

- `POST /api/schema/load` takes the query parameter `force`. The check runs under the global schema
  lock, after the candidate schema is built and before the validation, the migrations and any write,
  so a load that changes nothing is accepted and returns the unchanged hash. Its refusal, and the one
  of the four mutations below, is `SCHEMA_CHANGE_STAGED_REFUSED_ERROR`, which ends "or retry with
  force set to true."
- `SchemaDropdownAdd`, `SchemaDropdownRemove`, `SchemaEnumAdd` and `SchemaEnumRemove` take `force`,
  and check under the global schema lock.
- `BranchMerge` calls `refuse_branch_merge` before the merge flow is submitted
  (`SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR`, which ends "before you merge the branch.").
- `CoreProposedChangeMerge`, and the update of a proposed change to `merged`, call
  `refuse_proposed_change_merge` before the proposed change is set to `merging`
  (`SCHEMA_CHANGE_STAGED_PROPOSED_CHANGE_MERGE_REFUSED_ERROR`, which ends "before you merge the
  proposed change."), so a refusal leaves the proposed change `open`.
- The merge flow `core/branch/tasks.py::merge_branch` calls `refuse_merge` again under the global
  merge lock, before it sets the write protection, because a staging can be accepted after the
  mutation checked and before the flow starts. The text is the proposed change one when the flow has
  a `proposed_change_id`.
- `BranchMergeOrchestrator` calls `refuse_merge` a third time once it holds the global graph lock,
  which includes the global schema lock. A staging holds that lock from its check of the write
  protection to its write, so a staging that checked before the protection was set has written by
  then. This refusal writes nothing and lifts the write protection. Each refusal of the flow leaves
  the branch `OPEN`, and the proposed change merge flow sets the proposed change back to `open` and
  fails with the refusal text.
- A Git repository sync loads the schema files of a branch with `force`
  (`git/integrator.py::InfrahubRepositoryIntegrator.import_schema_files`), so a staged change does
  not stop the import of a repository; when the files change the schema of the branch, the impact
  then reads `out_of_date`. While the branch is `APPLYING` or `APPLY_FAILED`, the write block
  refuses the load of a sync too.

A merge into the branch, a rebase and an upgrade of the branch are not refused.

## The records of an apply

An apply is an application of type `apply` with one `direct` step, linked to the staged schema
change. The update writes the migration records of the step as a load does, each with an edge to
the operations of the staged schema change that caused it, so `causes` of a migration and
`migrations` of an operation return them ([Schema Change Causes](schema-change-causes.md)). The
records are created `waiting` before the migration flow is submitted. The flow writes nothing once
the step is no longer `running` ([How a load records its schema
change](schema-change-recording.md#how-a-load-records-its-schema-change)), so a flow that waits for a
task worker after the worker of the apply stopped writes nothing once the recovery has set the step
to `failed`.
`SchemaChangeRepository` writes and reads them, with the `Query` classes of
`core/schema_change/queries/staged_apply.py`:

- `start_staged_apply` (`SchemaChangeStagedApplyStartQuery`): creates a `running` application of
  type `apply` at the timestamp given, with `branch_schema_changed_at`, the `schema_changed_at` of
  the branch before the apply (not set when the branch had none; a load or a merge never sets it),
  and one `running` `direct`
  step with the same timestamp, linked to the staged schema change, whose summary it takes. The
  application keeps that timestamp as the start of the apply. The schema change stays `staged`. It
  returns `None` and creates nothing when the schema change is not stored, is not `staged` on the
  branch given, or already has a `running` `apply` application.
- `set_staged_apply_update_at` (`SchemaChangeStagedApplyUpdateStartQuery`): sets the `at` and
  `updated_at` of the step of the running application to the timestamp of the update.
- `mark_staged_applied` (`SchemaChangeStagedApplyMarkAppliedQuery`): sets the schema change, the
  step and the application to `applied`, with the version, `applied_at` and the parent, and deletes
  the impact with its step and records. The applications of earlier applies of the schema change
  stay. It writes nothing when the parent is not stored.
- `mark_staged_refused` (`SchemaChangeStagedApplyEndQuery`): sets the application to `refused` with
  the text as its error, and its step to `not_reached` with no error.
- `mark_staged_failed` (`SchemaChangeStagedApplyEndQuery`): sets the application and its step to
  `failed` with the error, and closes the migration records of the step as the failure of a load
  does ([When each status is set](schema-change-recording.md#when-each-status-is-set)). The schema
  change stays `staged` and keeps its impact. The apply calls it only when the rollback of a failed
  update completed; after a rollback that did not complete, or after the worker stopped, the
  recovery calls it once it rolled the writes back.
- `fail_stopped_apply_step` (`SchemaChangeStoppedApplyStepFailQuery`): sets the step of the running
  application to `failed` with the error, unless a migration record of the step is `running`, and
  leaves the application `running`. With `fail_running_migrations`, which the recovery passes with
  `--force`, a `running` record does not stop it: it sets that record to `failed` with the error
  added to its errors, and leaves the other records as they are. It returns
  `StoppedApplyStepFailure`: `FAILED`, `MIGRATION_RUNNING` when it wrote nothing because of a
  `running` record, or `APPLY_ENDED` when the application is not the `running` application of an
  apply.
- `list_running_staged_applies` (`SchemaChangeRunningStagedApplyListQuery`): the `running` `apply`
  applications of the staged schema change of one branch, or of every branch, in the order of the
  branch: the IDs of the schema change, the application and the step, the `at` of the application
  (the start of the apply), the `at` of the step (the timestamp of the update once the update
  started, or else the start of the apply), `branch_schema_changed_at`, and whether a migration
  record of the step is `running`. With no branch, it reads every `SchemaChange`
  vertex, because no index holds the status; the recovery command that calls it runs by hand and
  rarely.

`set_staged_apply_update_at`, `fail_stopped_apply_step` and the three statements that end an apply
take the ID of its application, and write only when it is the `running` application of an `apply`
whose schema change is `staged`; each returns whether it wrote, and `fail_stopped_apply_step` also
whether a `running` migration record stopped it.

The statements that write an apply take the write lock of the schema change first, and read the
status of the schema change and of the application only after a new match. `start_staged_apply`
links its step to the schema change in the same statement. So a staging, a discard, or a
recalculation that waits behind the start of an apply finds its `running` application, and writes
nothing. A start that waits behind a discard finds no schema change and creates nothing. Of two
statements that end the same apply, the second finds the application no longer `running` and writes
nothing. `mark_staged_applied` takes the lock of the schema change, then that of the impact.
`fail_stopped_apply_step` takes the lock of the schema change, then that of the step, and reads the
migration records after it. A migration sets its record to `running` under the lock of the step,
only while the step is `running`, so the statement either finds that record or makes the migration
find the step `failed`. A migration whose record the forced statement set to `failed` while its
worker still runs it writes no later status, because the step is no longer `running`.

An applied staged schema change keeps the `created_at` of its staging, so `created_at` does not give
the order of the versions: a load forced between the staging and the apply has a lower version and
a later `created_at`. The history lists it by `applied_at`, as every applied schema change
([Reading the history](schema-changes.md#reading-the-history)).

The application and its step are set:

- `running`: by `start_staged_apply`;
- `applied`: by `mark_staged_applied`, with the schema change;
- `refused`, with the step `not_reached`: by `mark_staged_refused`;
- `failed`: by `mark_staged_failed`. The recovery sets the step alone to `failed` first, with
  `fail_stopped_apply_step`.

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
and returns its task. It needs `manage_schema`, and is in no
allowlist of [the GraphQL middleware](branch-status.md#1-graphql-middleware-catch-all), so it is
refused on a merged branch, on a branch that needs a rebase, and while a merge runs. It raises
`StagedSchemaChangeNotFoundError` when the branch holds no staged schema change, and
`StagedSchemaChangeReplacedError` (409) when the branch stages another schema change than the one of
the ID, because a new staging replaces the staged schema change and the apply would otherwise apply
a change that its user did not review. It is refused while an apply runs and after an apply stopped
([the states that refuse it](#refusals-while-an-apply-runs-or-after-it-stopped)). The mutation
writes no record: the flow creates the application of the apply, and checks the ID again, because a
staging can replace the schema change between the mutation and the flow. The submission tags the
run with the branch (`WorkflowTag.BRANCH`), as the submission of a calculation does, and the run is
named "Apply the staged schema change", without the branch.

The flow raises `StagedSchemaChangeNotAppliedError` for every apply that the applier returns as not
applied: a refusal, or a failure that it records without an error to raise, such as an impact that
could not be calculated or an application that ended before the update. The task then fails with the
text of the refusal or of the failure. An error that the calculation or the update raises fails the
task with that error.

## The steps of an apply

- Before it waits for the locks, and again under them, the apply refuses a branch with no staged
  schema change, a staged schema change other than the one of the request
  (`SCHEMA_CHANGE_STAGED_APPLY_REPLACED_ERROR`), and an apply that runs or that stopped. Under the
  locks it also refuses a branch that `BranchStatusChecker.check` refuses. These refusals write no
  record, so the task fails with their text and the staged schema change gets no step. The text of
  a replaced schema change gives the advice of the 409 of the mutation: read the staged schema
  change of the branch again and review it before applying it. The read before the locks keeps a
  second apply from waiting behind the lock of a worker that stopped. Under the apply lock no other
  apply runs, so a `running` application found there is one that an earlier apply left, and it is
  refused with the text of `LEFT_RUNNING`.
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
- An update that raises has already been rolled back by the coordinator. The apply sets the
  application to `failed` with the text of the error, and raises the error again. The schema change
  stays `staged`, with the impact that the apply calculated.
- A cancellation while the application is written does not stop the write, and then sets the
  application to `failed`. Once the update starts, a cancellation does not stop it or the events
  after it, as for [a load](schema-change-recording.md#how-a-load-records-its-schema-change). A
  cancellation during the calculation sets the application to `failed`, because an application left
  `running` reads as an apply whose worker stopped. A worker that stops leaves the application
  `running`.
- After the update, the worker refreshes its cached branch and schema hash, sends
  `SchemaChangeAppliedEvent`, then sends `SchemaUpdatedEvent` as its child. The meta of the child is
  built before the applied event is sent, because building it sets `has_children` on the parent. A
  refused or failed apply sends no event. An error of the refresh or of either event is logged, and
  the apply still returns the applied version, because the schema change is already `applied`.

## The locks of an apply

- The apply holds three locks until it ends, in this order: the impact lock of the branch
  (`SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE`), the apply lock of the branch
  (`SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE`), then the global schema lock. A calculation of the
  impact holds the impact lock, then waits for the local schema lock when it reloads the schema, so
  an apply that took the schema lock first and then waited for the impact lock would never end. The
  calculation that the apply runs enters the impact lock that the apply holds. The schema lock keeps
  a schema load from changing the schema of the branch between the calculation and the update.
- The schema lock is global, so every schema load on every branch waits for the apply, and so does
  a merge, because the global graph lock includes the global schema lock. A merge sets its write
  block on the source branch and the default branch before it waits for the graph lock, so both
  branches refuse writes until the apply ends. A schema load on the default branch must wait,
  because a branch schema is processed against the schema of the default branch, and a load there
  between the calculation and the update would change what the apply validated.
- The apply lock has no time to live, because the worker that holds it is what shows whether an
  apply still runs or whether its worker stopped (`staging/apply_state.py::StagedApplyStateReader`).
  The apply asks for the impact lock with the time to live and the renewal of a calculation
  (`SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS`, `renew=True`), because the lock registry raises
  `ValueError` when one lock is asked for with another time to live or renewal. A Redis lock is
  renewed while the apply holds it ([the lock of a
  calculation](schema-change-staging.md#how-the-impact-is-calculated)), so its time to live only
  releases the lock of a worker that stopped. A local lock has no time to live.
- The `clean-up-deadlocks` flow (`locks/tasks.py`) deletes every lock that a worker that is not
  active took more than `clean_up_deadlocks_interval_mins` ago, the apply lock and the global schema
  lock of a stopped apply included. The schema loads, stagings and merges that waited then go ahead,
  while the branch still holds the writes of the stopped apply, and the apply reads as
  `STOPPED_WITHOUT_LOCK`, so its recovery needs `--force`.
- A rebase of another branch waits for the global schema lock of a stopped apply, as the other actions do. Two
  operations delete that lock earlier than the flow, and keep the apply lock, so the apply still reads as `STOPPED`:
  the end of a stopped rebase of another branch (`StoppedRebaseEnder.end`), and a rebase that an upgrade runs on
  another branch (`build_rebase_orchestrator` with `GLOBAL_LOCKS_OF_A_REBASE`). Both use
  `StaleLockCleaner.clear_if_holder_dead`, which has no age limit. The actions that waited then go ahead while the
  branch of the stopped apply still holds the writes of that apply.
- A rebase of the branch of an apply that runs or stopped is refused before it deletes a lock
  ([refusals](#refusals-while-an-apply-runs-or-after-it-stopped)).

## Refusals while an apply runs or after it stopped

Staging, `SchemaChangeStagedImpactCalculate`, `SchemaChangeStagedApply`,
`SchemaChangeStagedDiscard`, `BranchDelete`, `BranchRebase`, the rebase of a branch, and a build of
the [staged schema view](schema-change-staged-view.md) call
`staging/apply_gate.py::StagedApplyGate.refuse_unfinished_apply`.
It reads the staged schema change of the branch and the state of its apply, and raises
`StagedSchemaChangeApplyUnfinishedError` (422) with the text of
`staging/apply_state.py::describe_unfinished_apply`:

| State | When | The text names |
| --- | --- | --- |
| `RUNNING` | The application of an apply is `running`, and it started less than the grace period ago or an active worker holds the apply lock | No command |
| `STOPPED` | The application is `running`, the grace period has passed, and a worker that is not active holds the apply lock | `infrahub recover apply <branch>` |
| `STOPPED_WITHOUT_LOCK` | The application is `running`, the grace period has passed, and the apply lock is absent or its token names no worker | `infrahub recover apply <branch> --force` |
| `LEFT_RUNNING` | The apply holds the apply lock and finds a `running` application; it reads neither the lock nor the workers | `infrahub recover apply <branch> --force` |

The grace period is `INFRAHUB_MERGE_FAILURE_GRACE_PERIOD_SECONDS`, as for [the detection of a failed
merge](branch-status.md#failed-merge-detection).

The write of a staging, a recalculation or a discard writes nothing when it finds a `running`
application, so the request reads the staged schema change again before it answers. When no apply
runs or stopped by then, the apply that the write found has ended, and
`StagedApplyGate.refuse_apply_found_running` raises
`SCHEMA_CHANGE_STAGED_APPLY_ENDED_DURING_REQUEST_ERROR`, which tells the user to retry. A
recalculation whose read finds another staged schema change raises
`StagedSchemaChangeReplacedDuringRecalculationError` (409), which tells the user to recalculate
again (`staging/recalculator.py::StagedImpactRecalculator`).

A rebase is refused because the recovery rolls back the writes on the branch at the `at` of the step
of the apply ([recovery](#recovery-of-a-stopped-apply)), and a rebase changes the edges that hold
that timestamp: it sets the start time of each edge of the branch that is open at the rebase time to
that time, and it deletes each edge of the branch that ends before it. What a recovery does after
such a rebase is not tested. The refusal runs in two places:

- `BranchRebase` calls the gate before it submits the rebase flow, so the response of the mutation
  holds the refusal.
- `RebaseOrchestrator.rebase` calls the gate first, before it reads the state of a rebase, deletes
  a global lock, takes the rebase lock or writes `NEED_REBASE` and `rebase_started_at`. This covers
  an apply that started after the mutation checked, and the rebase of an upgrade. A refused rebase
  writes nothing and deletes no lock. The gate is read once: an apply that starts after this read
  and before the rebase sets `NEED_REBASE` is not refused by it, and after that the apply is
  refused for the status of the branch ([the request](#the-request)).
- The gate of the rebase reads the active workers from the reader that the rebase was built with.
  The rebase of an upgrade (`rebase_branch_during_upgrade`) reads them from the heartbeats in the
  cache ([The rebase of an upgrade](branch-status.md#the-rebase-of-an-upgrade)), so with every
  worker stopped an apply reads as `RUNNING` only during the grace period of the settings, then as
  `STOPPED` or `STOPPED_WITHOUT_LOCK`. `StagedSchemaChangeApplyUnfinishedError` is a `ValidationError`, so
  `cli/db.py::trigger_rebase_branches` prints the branch as `FAILED` and rebases the next branch.

## Recovery of a stopped apply

`infrahub recover apply [BRANCH] [--yes] [--force]` (`cli/recover.py`) runs
`staging/apply_recoverer.py::StagedApplyRecoverer`. It reuses the components of [the recovery of a
failed merge](merge-failure-recovery.md#the-shape-of-recovery): `GraphRollbacker`,
`DestinationSchemaRealigner` and `StaleLockCleaner`. Nothing detects a stopped apply in the
background; the state is read when a request or the command runs.

- The recovery reads `list_running_staged_applies` for the branch given, or for every branch, and
  the state of each apply. It skips an apply that is `RUNNING`. Without `--force` it refuses an apply
  that is `STOPPED_WITHOUT_LOCK` (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_LOCK_ABSENT_ERROR`), and one
  with a migration record of its step `waiting` or `running`
  (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_MIGRATION_UNFINISHED_ERROR`), because a worker may still
  write for it.
- The command prints the preview, which writes nothing, and asks for confirmation unless `--yes`. It
  then recovers only the applies that the preview listed as recoverable, so an apply that stops
  between the preview and the confirmation is left for the next run. It prints one line for each
  apply, and exits with status 1 when the confirmation is declined or an apply is refused or not
  recovered.
- Each apply is recovered on its own, in this order: it rolls back the writes at the `at` of the step
  on the branch with `RollbackScope.AT_TIMESTAMP`, because other writers may still write on the
  branch; it restores the schema hash with `branch_schema_changed_at`, as the realignment after a
  merge does ([Destination schema metadata](merge-failure-recovery.md#destination-schema-metadata));
  it clears the locks; then it calls `mark_stopped_apply_failed` with
  `SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR`. The records are ended last, so a run that stops before
  them finds the apply again. The schema change stays `staged`.
- The locks: it deletes the impact lock, the apply lock of the branch and the global schema lock
  when a worker that is not active holds them. With `--force` it also deletes the apply lock and the
  global schema lock when their token names no worker; they have no time to live, and the impact
  lock ends with its own.
- A step that raises ends the recovery of that apply with a failure that names the step and the
  error, and the next apply is still recovered. A failure of the records update, after the locks were
  cleared, tells the operator to run again with `--force`, because a run without it finds no lock
  and refuses. When `mark_stopped_apply_failed` writes nothing, because the apply already ended, the
  recovery reports a failure (`SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR`) after the
  rollback.
- A second run finds no `running` application and reports that there is nothing to recover.

## Requests refused while a schema change is staged

While a branch holds a staged schema change, a merge of the branch is refused, with no argument
that overrides the refusal, and a change to its schema is refused unless the request passes
`force`, so the schema of the branch changes under the impact only when the request asks for it.
A forced change that changes the schema makes a `DONE` impact out of date, and an apply calculates
the impact again before it changes the schema. The user applies
or discards the staged change, then merges. `staging/guard.py::StagedSchemaChangeGuard` raises
`StagedSchemaChangeRefusedError` (422) with one text per action, held as constants in
`core/schema_change/constants.py`. Each text names the branch only, because the refused user may
not be allowed to view the staged change. A forced request leaves the change staged.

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
  then reads `out_of_date`.

A merge into the branch, a rebase and an upgrade of the branch are not refused for a staged schema
change. A rebase of the branch, the one of an upgrade included, is refused while an apply of the
staged schema change runs and after one stopped
([refusals](#refusals-while-an-apply-runs-or-after-it-stopped)).

## The records of an apply

An apply is an application of type `apply` with one `direct` step, linked to the staged schema
change. The update writes the migration records of the step as a load does, each with an edge to
the operations of the staged schema change that caused it, so `causes` of a migration and
`migrations` of an operation return them ([Schema Change Causes](schema-change-causes.md)). The
records are created `waiting` before the migration flow is submitted, so a flow that waits for a
task worker after the worker of the apply stopped counts as an unfinished migration, and the flow
writes nothing once the step is no longer `running` ([How a load records its schema
change](schema-change-recording.md#how-a-load-records-its-schema-change)).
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
- `mark_staged_failed` and `mark_stopped_apply_failed` (the same query): set the application and its
  step to `failed` with the error, and close the migration records of the step as the failure of a
  load does ([When each status is set](schema-change-recording.md#when-each-status-is-set)). The
  schema change stays `staged` and keeps its impact.
- `list_running_staged_applies` (`SchemaChangeRunningStagedApplyListQuery`): the `running` `apply`
  applications of the staged schema change of one branch, or of every branch, in the order of the
  branch: the IDs of the schema change, the application and the step, the `at` of the application
  (the start of the apply), the `at` of the step (the timestamp of the update once the update
  started, or else the start of the apply), `branch_schema_changed_at`, and whether a migration
  record of the step is `waiting` or `running`. With no branch, it reads every `SchemaChange`
  vertex, because no index holds the status; the recovery command that calls it runs by hand and
  rarely.

`set_staged_apply_update_at` and the four statements that end an apply take the ID of its
application, and write only when it is the `running` application of an `apply` whose schema change
is `staged`; each returns whether it wrote.

The statements that write an apply take the write lock of the schema change first, and read the
status of the schema change and of the application only after a new match. `start_staged_apply`
links its step to the schema change in the same statement. So a staging, a discard, or a
recalculation that waits behind the start of an apply finds its `running` application, and writes
nothing. A start that waits behind a discard finds no schema change and creates nothing. Of two
statements that end the same apply, the second finds the application no longer `running` and writes
nothing. `mark_staged_applied` takes the lock of the schema change, then that of the impact.

An applied staged schema change keeps the `created_at` of its staging, so `created_at` does not give
the order of the versions: a load forced between the staging and the apply has a lower version and
a later `created_at`. The history lists it by `applied_at`, as every applied schema change
([Reading the history](schema-changes.md#reading-the-history)).

The application and its step are set:

- `running`: by `start_staged_apply`;
- `applied`: by `mark_staged_applied`, with the schema change;
- `refused`, with the step `not_reached`: by `mark_staged_refused`;
- `failed`: by `mark_staged_failed` or `mark_stopped_apply_failed`.

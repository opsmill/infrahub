# Staged Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-candidates.md](schema-change-candidates.md), [branch-status.md](branch-status.md), [async-tasks.md](async-tasks.md)

A staged schema change is a `SchemaChange` with the status `staged`: its operations are stored, and
nothing is applied to the schema or the data of the branch. Its impact is a `SchemaChangeImpact` of
type `staged`, which holds what the operations would migrate and which constraints would fail. A
branch holds at most one staged schema change. The records, and each statement that writes or reads
them, are in
[Schema Changes](schema-changes.md#the-staged-schema-change-and-its-impact). This document covers
the requests that stage, recalculate, and discard, the calculation of the impact, the fields
that are calculated when the impact is read, and the apply. The code is in
`backend/infrahub/core/schema_change/staging/`.

## Staging

`POST /api/schema/stage` (`api/schema.py::stage_schema`) takes the files of a schema load and
answers `202` with the ID of the staged schema change, the ID of the task that calculates the
impact, the schema diff, and the warnings.

- The operations are built as a load builds them. The request reads the files and builds the
  candidate schema over the schema of the branch with the same functions as `POST /api/schema/load`
  ([Schema Change Candidates](schema-change-candidates.md)), so files that are not a valid update
  of the schema of the branch are refused with the error of a load, and the stored operations are
  the ones a load would store. The request runs no validation and no migration: the calculation
  does.
- Staging is refused while an apply of the staged schema change of the branch runs, and after one
  stopped ([Requests refused while an apply runs or after it stopped](#requests-refused-while-an-apply-runs-or-after-it-stopped)).
  The check runs before the global schema lock, which an apply holds until it ends, and again
  under it. The statement that stages writes nothing when the staged schema change it replaces has
  a `running` application, and the request then refuses with the state of the apply that it reads
  again.
- The same branches are refused as for a load. `BranchStatusChecker.check` runs before the
  global schema lock and again under it, on the branch read from the database, because the branch
  can change while the request waits for the lock. The request needs `manage_schema`, and
  `edit_default_branch` on the default branch.
- Files that change nothing store nothing. When the diff is empty, or when its changes give no
  operation, the staged schema change that the branch holds stays, no event is sent, and
  `schema_change_id` and `task_id` are null.
- Staging replaces the staged schema change of the branch, with its impact, in the statement
  that creates the new one (`SchemaChangeRepository.stage_schema_change`), under the global schema
  lock.
- `SchemaChangeStagedEvent` is sent before the calculation is submitted, and also when the
  submission raises, because the event tells that the schema change is stored.

The mutation `SchemaChangeStagedImpactCalculate` replaces the impact of the staged schema change
with a `running` one and submits its calculation. It runs `BranchStatusChecker.check`, needs
`manage_schema`, and raises `StagedSchemaChangeNotFoundError` (404) when the branch holds no staged
schema change. It is refused while an apply runs and after an apply stopped. The statement that
replaces the impact writes nothing while the application of an apply is `running`, so the mutation
reads the state of the apply again when the statement wrote nothing.

Both requests submit the flow through
`staging/calculation_submitter.py::StagedImpactCalculationSubmitter`, so that a `running` impact
always has a task or is replaced by a recalculation:

- When the submission raises, the submitter sets the impact to `failed` with
  `SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR` and raises the error of the submission. When
  `fail_impact` raises too, that error is logged, the caller still receives the error of the
  submission, and the impact stays `running`.
- A cancellation of the request does not stop the submission
  (`cancellation.py::finish_despite_cancellation`): the impact has a task or is `failed` before the
  cancellation is raised.

## How the impact is calculated

`staging/calculator.py::StagedImpactCalculator.calculate` runs in the flow
`schema-change-staged-impact-calculate`, and changes neither the schema nor the data of the branch.

- One calculation runs on a branch at a time. It holds the lock of the branch in the namespace
  `schema-change-staged-impact`, with a time to live of
  `SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS`, so the lock of a worker that stopped is released.
  An impact that is `running` for longer than that time did not finish, and a recalculation
  replaces it.
- A calculation of a replaced impact stores nothing. It stops when the impact or the staged
  schema change is not stored, or when `set_impact_task_id` writes nothing, and each later write
  matches a `running` impact only.
- The schema is the one the database holds. `BranchSchemaReader` compares the hash of the schema
  in the registry with the stored hash of the branch, because a worker that missed a broadcast holds
  an older schema. When they differ, it reloads the schema, the cached branch, and the GraphQL
  schema together (`tasks/registry.py::reload_branch_registry`), under the local schema lock, so no
  reader pairs the new schema with the older hash. The impact stores the hash of the schema it used.
- Nothing is planned for operations that no longer fit
  ([Invalid operations and the schema error](#invalid-operations-and-the-schema-error)).
- One step is planned: a `direct` step from the schema of the branch, with no conflict
  resolution. A step that the planner refuses sets the impact to `failed` with the text of the
  refusal.
- The validations read the branch as it was isolated, and the migrations are counted at
  `calculated_at`, the time taken before the branch was read. The step is `passes` when every
  validation passed, and `would_fail` otherwise.
- Each migration is counted on a session of its own,
  `SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY` at a time, so `MigrationImpactCounter` refuses a
  database that is a transaction, whose writes those sessions would not read.

When a stage raises an `Exception`, the calculator logs it with the `infrahub.tasks` logger, so the
log of the task holds it, and sets the impact to `failed` with a fixed text that names the stage:
reading the impact, the branch and its schema, checking the operations, planning, running the
validations, counting the migrations, or storing the impact (the
`SCHEMA_CHANGE_STAGED_IMPACT_*_ERROR` constants of `core/schema_change/constants.py`). The impact
never stores the text of the exception, which can hold details of the database. When `fail_impact`
itself raises, `calculate` raises that error and the impact stays `running`. A cancellation is not
caught, and also leaves the impact `running`.

### The counts of a planned migration

`SchemaMigration.count_changes` builds the queries that the migration would run and asks each for
its counts, so the count and the write select the same nodes. For each kind, `kind_counts` holds
the number of nodes the migration would change (`node_count`) and the number of values it would
delete (`deleted_count`). A kind that several queries of the migration select gets the highest node
count of them, because they select the same nodes, and the sum of their deleted counts, because each
query deletes other values. A kind with no node to change has no entry.

Every migration is counted on the graph as it is at `calculated_at`, before any write. A migration
that selects nodes by a kind or a name that an earlier migration of the same schema change writes
is therefore counted before that write, and its count is not what applying the schema change would
change. When a schema change renames the kind `TestCar` to `TestAuto` and removes its attribute
`color`, the removal is counted on `TestAuto`, which no node has yet, and has no entry. A migration
that is alone on its kind and its field in the schema change is not affected.

## Invalid operations and the schema error

The branch's schema can change after staging, so
`staging/operation_checker.py::StagedOperationChecker` compares the stored operations with the
schema of the branch before anything is planned. The applier does not compare the previous value of
an operation, so without this check an operation would be applied over a value that the schema
owner never viewed.

Each operation is compared with the schema after the operations before it, so an operation that an
earlier one of the same schema change makes valid is not reported. An operation that no longer fits
gives one entry of `invalid_operations`, with its position, a reason, and `current_value`:

| Reason | When | `current_value` |
| --- | --- | --- |
| `element_removed` | The kind, attribute, or relationship that the operation targets is not in the schema | Null |
| `value_changed` | The property, or the name of a kind that is renamed, differs from the previous value of the operation | The value in the schema |
| `element_exists` | The kind, attribute, or relationship that the operation adds, or the new name of a kind, is in the schema | The definition of the element on the branch |

A `value_changed` operation is still applied in memory, so the operations after it are compared
with the schema that the staged schema change would produce. The two other reasons leave the schema
as it is.

When every operation fits, the checker processes the resulting schema once
(`SchemaChangeApplier.finish`). Processing the schema after each operation would report a state
that the schema change only passes through, for example a relationship added before the kind it
points to. A `ValueError`, a `ValidationError`, or a `SchemaNotFoundError` of that processing
becomes `schema_error`, with the text that a schema load shows for it.

With an invalid operation or a schema error, the impact is completed as `done` with them and with
no step and no `schema_diff`, because the counts would describe a schema that cannot exist. A
schema error is not a `failed` impact: `failed` means that the calculation raised an error, and a
recalculation of a schema error gives the same schema error until the branch's schema or the staged
schema change differs.

A rebase does not update the names in a staged schema change, as it does for the applied ones
([What a rebase writes](schema-changes.md#what-a-rebase-writes)). A staged schema change that names
a kind or a field that the default branch renamed is `out_of_date` after the rebase, and its
recalculation reports `element_removed`.

## Fields calculated when the impact is read

`out_of_date` and `data_changes` of `InfrahubSchemaChangeImpact` are not stored, because both
compare the impact with the branch as it is at the time of the read. They run their queries for one
impact: a branch holds one staged schema change, and `InfrahubSchemaChange` returns the schema
changes of one branch. Both read nothing for a `running` or `failed` impact: `out_of_date` is null,
and `data_changes` is empty.

- `out_of_date` reads the branch from the database, not from the registry of the worker, and is
  true when its `schema_hash.main` or its `branched_from` differs from the value that the impact
  stores (`models.py::SchemaChangeImpact.is_out_of_date`). A change of the data does not set it.
- `data_changes` comes from `staging/impact_data_change_reader.py::StagedImpactDataChangeReader`.
  It reads the kinds that the migration and validation records of the impact name
  (`list_impact_record_kinds`), then counts with `StagedDataChangeCounter` the nodes of each kind
  that the impact's branch or the global branch changed after `calculated_at`. Every kind has an
  entry, with 0 when none of its nodes changed.

The count follows these rules:

- A renamed kind is counted under its current name. A record names a kind as the staged schema
  change leaves it, and the nodes of the branch keep their current label until the schema change
  is applied. A kind that a `node_rename` operation renames is counted under the name before the
  operation, and its entry shows the new name, as the record does.
- Only the branch and the global branch are counted. A branch other than the default branch does
  not count the changes of the default branch, which the validations did not read either. A node
  counts for its kind and for each generic that its kind inherits from. A change to a peer of
  another kind is not counted, although a constraint can involve it.
- The count reads at most `SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT` changed edges.
  `DataChangeCountQuery` starts from the indexes on the start and the end of each edge type, which
  hold the edges of every branch, so the limit counts the edges of every branch. When the read
  stopped at the limit, each count is a lower bound and `more` is true on every entry.

## Discarding

The mutation `SchemaChangeStagedDiscard` calls
`staging/discarder.py::StagedSchemaChangeDiscarder.discard`, which deletes the staged schema change
of the branch and its impact in one statement
(`SchemaChangeRepository.discard_staged_schema_change`), and raises
`StagedSchemaChangeNotFoundError` when the statement deleted nothing.

- It is allowed on a branch that needs a rebase, and while a merge runs or waits for its
  recovery, through the allowlists of
  [the GraphQL middleware](branch-status.md#1-graphql-middleware-catch-all), because it writes
  only the records and changes neither the schema nor the data of the branch. It is refused on a
  merged branch, which accepts no change.
- It needs `manage_schema`, as the other requests do.
- It is refused while an apply runs and after an apply stopped. The statement deletes nothing
  while the application of an apply is `running`, so the mutation reads the state of the apply
  before the statement, and again when the statement deleted nothing.
- `SchemaChangeDiscardedEvent` holds the ID that the statement returns, which is the schema
  change that it deleted. An ID read before the statement could name another schema change,
  because a staging can replace the staged schema change between the read and the statement.
- A calculation that still runs stores nothing, because its writes match a `running` impact
  that is still linked to its schema change.

## Applying

The mutation `SchemaChangeStagedApply` submits the flow `schema-change-staged-apply` with the
branch and the ID of the staged schema change, and returns its task. It needs `manage_schema`, runs
`BranchStatusChecker.check`, and is in no allowlist of
[the GraphQL middleware](branch-status.md#1-graphql-middleware-catch-all), so it is refused on a
merged branch, on a branch that needs a rebase, and while a merge runs. It raises
`StagedSchemaChangeNotFoundError` when the branch holds no staged schema change, and is refused
while an apply runs and after an apply stopped. The mutation writes no record: the flow creates the
application of the apply.

The flow (`staging/tasks.py::apply_staged_schema_change`) calls
`staging/applier.py::StagedSchemaChangeApplier.apply`, the one entry point of an apply. The flow
raises `StagedSchemaChangeNotAppliedError` when the apply is refused or fails before the update, so
its task fails with the text of the refusal or of the failure. The applier delegates the
calculation to `staging/apply_planner.py::StagedApplyPlanner`, which records nothing, and the
refresh and the events to a `StagedApplyAnnouncer`
(`schema/load_applier.py::SchemaChangeAppliedNotifier`).

- The applier holds three locks until the apply ends, taken by
  `staging/apply_locks.py::StagedApplyLocks` in this order: the impact lock of the branch
  (`SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE`), the apply lock of the branch
  (`SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE`), then the global schema lock. A calculation of the
  impact holds the impact lock, then waits for the local schema lock when it reloads the schema, so
  an apply that took the schema lock first and then waited for the impact lock would never end. The
  calculation that the apply runs inline enters the impact lock that the apply holds. The schema
  lock keeps a schema load from changing the schema of the branch between the calculation and the
  update.
- The apply lock has no time to live, because its holder tells an apply that runs from one whose
  worker stopped (`staging/apply_state.py::StagedApplyStateReader`). The impact lock has the time to
  live of a calculation, `SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS`. On a Redis lock, an apply
  that runs for longer loses the impact lock: a calculation that another worker submitted before the
  apply can then take it, but it stores nothing because the apply replaced its impact, and staging
  and recalculation are refused while the apply runs. The release of the expired lock logs
  `Lock expired before it could be released`. A local lock has no time to live.
- Before it waits for the locks, and again under them, the applier refuses a branch with no staged
  schema change, a staged schema change other than the one the mutation named
  (`SCHEMA_CHANGE_STAGED_APPLY_REPLACED_ERROR`), and an apply that runs or that stopped. The read
  before the locks keeps a second apply from waiting behind the lock of a worker that stopped.
  Under the apply lock no other apply runs, so a `running` application found there is one that an
  earlier apply left, and it is refused with the text of `LEFT_RUNNING`.
- The application of the apply is created `running` before the impact is calculated, with the
  `schema_changed_at` of the branch before the apply. Its step holds the time the apply started.
  While the application is `running`, the discard, a new staging, and the replacement of the impact
  by a recalculation write nothing. The schema change stays `staged` until the apply succeeds.
- The apply replaces the impact and calculates it inline, with the calculator of
  [How the impact is calculated](#how-the-impact-is-calculated). An invalid schema change, a step
  that the planner refuses, and a validation that did not pass set the application to `refused`
  with a text that names each one and the number of its failing nodes
  (`staging/apply_planner.py::build_apply_refusal_text`). The text holds no value of a node.
- After the calculation, the applier takes a second timestamp, and writes it on the step of the
  application (`StagedSchemaChangeRecorder.start_update`) in a statement that commits before the
  update. A node that is created on the branch during the calculation is then older than the update,
  so the migrations change it, and a recovery that rolls back the writes at the timestamp of the
  step finds the writes of the update. When the application is no longer `running`, the statement
  writes nothing and the apply fails with `SCHEMA_CHANGE_STAGED_APPLY_ENDED_ERROR` without an
  update.
- The update runs through `SchemaUpdateCoordinator.execute` with the candidate of the planned step,
  at the second timestamp. The applier reads the next version of the branch before the update,
  which the schema lock keeps unchanged. The completion of the records
  (`staging/recorder.py::StagedSchemaChangeRecorder.complete`) is the final step of the update, so
  a completion that fails rolls the schema and the data back. It gives the schema change that
  version, sets `applied_at` to the second timestamp, and deletes the impact.
- An update that raises has already been rolled back by the coordinator. The applier sets the
  application to `failed` with the text of the error, and raises the error again. The schema change
  stays `staged`, with the impact that the apply calculated.
- A cancellation while the application is written does not stop the write, and then sets the
  application to `failed`. Once the update starts, a cancellation does not stop it or the events
  after it, as for [a load](schema-changes.md#how-a-load-records-its-schema-change). A cancellation
  during the calculation sets the application to `failed`, because an application left `running`
  reads as an apply whose worker stopped. A worker that stops leaves the application `running`.
- After the update, `SchemaChangeAppliedNotifier.announce_applied` refreshes the cached branch and
  the schema hash of the worker, sends `SchemaChangeAppliedEvent`, then sends `SchemaUpdatedEvent`
  as its child. The meta of the child is built before the applied event is sent, because building
  it sets `has_children` on the parent. A refused or failed apply sends no event.

### Requests refused while an apply runs or after it stopped

Staging, `SchemaChangeStagedImpactCalculate`, `SchemaChangeStagedApply` and
`SchemaChangeStagedDiscard` call `staging/apply_gate.py::StagedApplyGate.refuse_unfinished_apply`.
It reads the staged schema change of the branch and the state of its apply
(`StagedApplyStateReader`), and raises `StagedSchemaChangeApplyUnfinishedError` (422) with the text
of `staging/apply_state.py::describe_unfinished_apply`:

| State | When | The text names |
| --- | --- | --- |
| `RUNNING` | The application of an apply is `running`, and it started less than the grace period ago or an active worker holds the apply lock | No command |
| `STOPPED` | The application is `running`, the grace period has passed, and a worker that is not active holds the apply lock | `infrahub recover apply <branch>` |
| `STOPPED_WITHOUT_LOCK` | The application is `running`, the grace period has passed, and the apply lock is absent or its token names no worker | `infrahub recover apply <branch> --force` |
| `LEFT_RUNNING` | The applier holds the apply lock and finds a `running` application; it reads neither the lock nor the workers | `infrahub recover apply <branch> --force` |

The grace period is `INFRAHUB_MERGE_FAILURE_GRACE_PERIOD_SECONDS`, as for
[the detection of a failed merge](branch-status.md#failed-merge-detection). The applier builds its
refusal of an apply that did not end with the same function, through `StagedApplyGate.read`.

# Applying a Staged Schema Change

> Part of: `dev/knowledge/backend/` | Related: [schema-change-staging.md](schema-change-staging.md), [schema-changes.md](schema-changes.md), [branch-status.md](branch-status.md), [merge-failure-recovery.md](merge-failure-recovery.md)

## Requests refused while a schema change is staged

While a branch holds a staged schema change, a merge of the branch is refused, with no argument
that overrides the refusal, and a change to its schema is refused unless the request passes
`force`, so the schema of the branch changes under the impact only when the request asks for it.
A forced change that changes the schema makes a `DONE` impact out of date. The user discards the
staged change, then merges. `staging/guard.py::StagedSchemaChangeGuard` raises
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

A merge into the branch, a rebase and an upgrade of the branch are not refused.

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

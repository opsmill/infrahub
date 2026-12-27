# Schema Changes at Merge

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-staging.md](schema-change-staging.md), [merge-schema-checks.md](merge-schema-checks.md), [merge-failure-recovery.md](merge-failure-recovery.md), [branch-status.md](branch-status.md), [schema-change-causes.md](schema-change-causes.md), [schema-change-rebase.md](schema-change-rebase.md)

After merging the data, Infrahub applies the stored schema changes of both branches in version
order. The default branch gets a copy of each schema change it applies from the source branch.
A [pre-merge result](#the-before-merge-result) describes what a merge would do. A merge application
records what the merge did, including a refusal by the schema gate. An accepted merge without
schema steps has no application. See [Schema Changes](schema-changes.md) for the records and reads.

A rebase uses the same planner, gate, step applier and rollback handler with collaborators of its
own: read [Schema Changes at Rebase](schema-change-rebase.md) before changing one of them.

The code is in `core/merge/` (`operation_branches.py`, `schema_gate.py`,
`gate_validation_recorder.py`, `schema_plan_builder.py`, `before_merge_check.py`,
`schema_step_applier.py`, `steps_final_check.py`, `steps_completion.py`,
`schema_vertex_metadata.py`, `rollback_handler.py`, `state_restorer.py`), in
`core/schema_change/replay/` (the planner, its deciders, the step runner, the schema saver and the
migrator of a step, and the validation runner) and in
`core/schema_change/merge_application_repository.py::MergeApplicationRepository`, which writes and reads
the application of a merge, its steps, its validation records and its copies.

## The order of a merge

`core/merge/orchestrator.py::BranchMergeOrchestrator.merge` runs:

1. `MergeStartGate.block_writes` sets the write protection, which refuses writes to the default branch and
   branch creations until the merge ends (see [Branch Status](branch-status.md)).
2. Under the global graph lock, a staged schema change stops the merge before the gate runs.
   Otherwise the merge captures the state for rollback, sets the branch to `MERGING` with
   `merge_started_at`, and calls `GraphMerger.merge` with the merge timestamp. It holds the lock
   through the IPAM read or rollback so no schema load or rebase runs between steps or before the
   rollback removes their writes.
3. `GraphMerger.merge` updates the diff, then takes the diff lock. Under the lock it runs
   `MergeSchemaGate.check` and, on acceptance, calls `DiffMerger.merge_graph` with
   `excluded_kinds=INTERNAL_SCHEMA_NODE_KINDS`.
   The vertices of `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship` get no
   edge and no metadata.
   The bulk merge queries skip a vertex by its `kind`, because they read the open edges of the branch
   and not the diff: the diff holds no node for a schema property that the branch changed and then
   set back, and the branch still has an open edge for it.
4. `MergeSchemaStepApplier.apply` runs the steps, the final check and the completion.
5. The merge reads the IPAM details, releases the global graph lock, sets the branch to `MERGED` and
   lifts the write protection.

An error under the graph lock after the state capture triggers rollback (see
[When a merge fails](#when-a-merge-fails)).

`OperationBranches` gives the gate and the step applier the two branches of the merge. `source` and
`target` name them by the direction of the merge, so `target` is the branch that the merge writes.
`user_branch` and `default_branch` name them by their role: read `branched_from` and the diff from
`user_branch`. The class raises `ValueError` unless exactly one of the two is the default branch.
`builder.py::build_branch_merge_orchestrator` refuses the merge of a branch into itself with a
`ValidationError` before it creates the value.

The nodes and the schema of the default branch match before the merge timestamp and after the
timestamp of the last step, not between them. `DiffMerger.merge_graph` writes the nodes of the branch
at the merge timestamp, with the attributes, relationships and kinds of the branch's schema, and each
step writes its schema and its migrations at its own later timestamp. A read at a time between the
two, such as a GraphQL query with `at`, which resolves nodes with the schema of that time, finds:

- a node of the branch that holds an attribute, or belongs to a kind, that the schema of that time
  does not have yet;
- a node of the default branch that a later step has not migrated yet.

A merge that is rolled back leaves no state at any of these times.

## The plan

`MergeSchemaPlanBuilder.build` plans at a time that its caller gives (`at`): a merge gives the merge
timestamp, and the background calculation of the [pre-merge result](#the-before-merge-result) gives
the end time of its diff. In one query, the builder reads the schema changes that the branch had
applied at or before that time, and those that the default branch had applied after the branch's
`branched_from` and at or before that time. When neither side holds one, the plan has no step and
ends with the schema of the default branch at that time. Otherwise the builder loads the ancestor
schema at `branched_from` and calls `SchemaReplayPlanner.plan`.

The same query returns, for each branch, the highest applied version and the highest version applied
at or before the time. When the two are equal, the builder uses the current schema of the branch.
Otherwise the branch applied a schema change after the time, and the builder loads the schema of the
branch at that time from the database. The versions and the schema hashes of the plan are those of
that time.

In a merge and in a rebase, a schema that is not registered has a node cache of its own, and a
registered schema uses the node cache that the registry shares between its branches. A refresh of the
registry can run in the same process at any `await` of a merge or a rebase, and
`SchemaManager.purge_inactive_branches` then deletes from the shared cache each node schema that no
registered schema uses. With this rule, no step needs the schema lock for its schemas:

- `SchemaManager.load_schema_from_db` reads a new schema into a node cache of its own.
- `SchemaManager.set_schema_branch` moves the schema that it registers to the shared node cache, so the
  next purge deletes the node schemas that the schema stops using.
- The builder, the step applier and the save of a step copy a registered schema that they keep with
  `SchemaBranch.duplicate_with_own_cache`. The copy holds references to the node schemas, not copies of
  them. The candidates of one direction share one node cache, so a plan makes at most two such copies,
  whatever its number of steps. The step applier makes one more. A merge makes two more for each of its
  steps that saves the schema, and keeps them only until the step ends.

The builder reads conflict selections once, as they are when it runs. It resolves selections on elements
of the ancestor schema for replay. For freshness, it hashes the selections on elements of the schema of
either branch at the time of the plan. The background worker uses `BranchSchemaReader` to refresh stale
registry entries and copy each schema under the local schema lock. The merge uses the registry it
refreshed before the diff lock.

The planner plans two directions, each in version order:

- `default_on_branch`: the schema changes of the default branch, applied to the schema of the branch.
  These steps run their migrations only, on the nodes that came from the branch.
- `branch_on_default`: the schema changes of the branch, applied to the schema of the default branch.
  These steps save the schema and run their migrations.

For each direction, the deciders run in the order that `factory.py` gives them (`AdditionDecider`,
`RemovalDecider`, `RenameDecider`, `TakenNameDecider`, `ConflictDecider`, `NumberPoolDecider`,
`KindReferenceDecider`, `RenamedKindFieldDecider`), and a decision of an earlier decider wins on the
same operation. A decider leaves out an operation with a reason (`SchemaChangeLeftOutReason`, for
example `already_removed_on_default_branch`) or refuses a schema change with a text. The step applies
the other operations, moved to the names of the target side, and keeps the stored position of each
one (`operation_positions`).

When both sides add a kind or an element and the source side then renames it to a name that the
target side does not hold, `AdditionDecider` applies the addition under the last name and leaves out
the renames (`included_in_addition`). A path property, such as `human_friendly_id`, that the source
side set on the kind between the addition of an element and its last rename names the element by a
name before its last one; the step applies it with the last name, since no step applies the rename
that would rewrite it. The previous value of the operation is rewritten too, so the causes of the
step's validations count only the paths that the operation changed.

`SchemaReplayStepBuilder` builds the candidate of each step with
`SchemaCandidateBuilder.from_operations`, so its migrations and validations get causes at the stored
positions (see [Schema Change Causes](schema-change-causes.md)). An error of the applier or of
processing becomes the refusal text of the step, followed by the advice to make the branch's changes
again on a new branch, which starts with the current schema of the default branch. The steps after a
refused step are not checked, and the plan then has no final schema.

The refusals each end with what the user does. Examples from the deciders:

- `Both branches renamed <element>: the branch to '<name>', the default branch to '<name>'. Make the
  branch's changes again on a new branch without the rename.`
- `Both branches renamed <element> to '<name>'. Make the branch's changes again on a new branch
  without the rename.` (for a kind, an attribute or a relationship that both sides gave the same name)
- `Both branches added <element>. Remove it on the branch, or rename it on the branch.` (for a
  relationship: `Remove it on the branch.`)
- `The default branch removed <element>, which the branch changed. Remove it on the branch as well.`
- `The conflict on the property '<property>' of <element> is not resolved. Select the branch to keep
  for this conflict in a proposed change, and merge the proposed change.`
- A rename of an attribute or a relationship of a kind that the other side renamed, or of a generic
  that such a kind inherits, ends with `Make the branch's changes again on a new branch without the
  rename.`
- A change of the branch that names a kind that the default branch renamed ends with `Make the
  branch's changes again on a new branch created after the rename.`

## The checks before the first write

`MergeSchemaGate.check` deletes the applications of earlier merges of the branch that are not
`applied`, in batches of `SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE`. It reads the plan and stops
at the first check that refuses the merge.

1. The gate reports all refused steps and rename refusals together in one
   `MergeSchemaChangesRefusedError`. `RenamedFieldChangeDetector.detect` checks whether one side
   renamed an attribute or relationship and the other changed its value, using the diff with no
   query on the nodes. The text lists the first
   `SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES` node IDs and the total. For each side that
   renamed a kind, `RenamedKindNodeChangeDetector.detect` uses `KindNodeChangesQuery` to find nodes
   present on the default branch at `branched_from` that the other side changed. One refusal counts
   the nodes of the renamed kind, its inheriting kinds, and their profile and template kinds
   together. The rename moves all of them. The lookup uses `SchemaBranch.get_dependent_kinds` on the
   default branch schema at `branched_from`. When the source branch renamed the kind, every
   `IS_PART_OF` and `IS_RELATED` edge and every active `HAS_ATTRIBUTE` edge the default branch wrote
   after `branched_from` counts. The merge moves the node to a new vertex and leaves those edges on
   the old one. A deleted `HAS_ATTRIBUTE` edge does not count. Only a schema change removes an
   attribute, and the merge applies that change to the new vertex. When the default branch renamed
   the kind, only an active `HAS_ATTRIBUTE` edge of the branch counts, because the merge applies the
   branch's other changes to the node. A new value of an attribute changes only the attribute's
   vertex, which both node vertices share, so it never counts. An edge that has an end never counts
   either: the same side then undid what the edge wrote, so a peer or an attribute that one side
   added and then removed refuses nothing. The diff cannot answer this: its default branch side
   covers only the fields that the branch changed. The query starts from the nodes of the renamed
   kinds through the `Node(kind)` index, so its cost follows the size of those kinds, which the
   migration of the rename reads anyway, and not the number of edges that any branch wrote since
   `branched_from`.
2. `RefuseEveryConflictGate` refuses a direct merge for any diff conflict with `MergeRefusedError`.
   For a proposed change, `RefuseUnresolvedConflictGate` raises `MergeConflictsUnresolvedError` with
   the paths of conflicts that lack a selection or cannot be resolved.
3. The gate [validates the steps and then the data](merge-schema-checks.md). A `would_fail` step
   raises `MergeSchemaChangesRefusedError`. Otherwise, a data constraint violation raises
   `MergeConstraintsViolatedError`. Only a validation refusal can replace the
   [pre-merge result](#the-before-merge-result).

A step refusal names the schema change by summary and version: each line for a step starts with
`Schema change '<summary>' (version <n>):`. Rename refusals belong to no step. For a failed step
validation the
message names the constraint, the element, the number of failing nodes, and any causes. For a checker
error it says the validation could not run. A refusal for step validations ends with
`Fix the objects that fail these validations, and merge again.` when a node fails one, with
`Merge again to run the validations that could not run.` when a checker raised an error, and with both
lines when both happened. `ValidationsAdvice` chooses the lines for a merge, a rebase and an apply.
Neither message includes node values or raw errors. `schema_path_validate` logs the error of a checker
with its traceback. The log line belongs to the flow run `Validate schema migrations`, which is a
subflow with its own task in Infrahub, and not to the flow run of the merge, the rebase or the apply.

For every refusal above, the gate creates a merge application with the planned steps, even when
there are none, and closes it as `refused` with the message of the error it raises. For a refusal by
the validations, the gate stores the pre-merge result between these two writes:

1. It creates the application, with the status `running`.
2. It gives the outcomes of the validations to its `GateValidationRecorder`. The recorder of a merge,
   `MergeValidationRecorder`, replaces the [pre-merge result](#the-before-merge-result) and returns
   whether the details are stored. The gate skips this call when the data validation raised after a
   step validation failed.
3. It closes the application as `refused`. The message says whether the details are stored, so it is
   built after the storage.

The gate logs a database error during creation (`merge.schema_gate.refused_application_not_created`)
or close (`merge.schema_gate.refused_application_not_closed`) with its traceback, without replacing the
refusal. When the creation fails, the gate still stores the pre-merge result. If it created the
application but could not close it, [rollback](#when-a-merge-fails) can still close it. An error that
the recorder does not handle replaces the refusal and leaves the application `running`, and the
rollback closes it as `rolled_back`.

On acceptance, the gate creates an application only for a plan with steps, and then returns the plan.
The application is `running`, and each step starts as `skipped` if it applies no operation and
`waiting` otherwise. The gate also calls the recorder, and the recorder of a merge then stores nothing.

## The steps

`MergeSchemaStepApplier.apply` runs the `default_on_branch` steps first, then the `branch_on_default`
steps, and skips a step with no operation. Each step:

- takes a timestamp of its own, later than the merge timestamp and than the step before it (the
  current time, or one microsecond after the earlier one when the clock does not read later);
- runs its migrations with `operation_ats` set to the merge timestamp and the timestamps of the
  earlier steps; the schema save does not read them;
- runs its migrations on a node scope: a `default_on_branch` step on the nodes that the branch's diff
  lists as changed (`BranchDiffNodesScope`), a `branch_on_default` step on the nodes created on the
  default branch or the global branch after `branched_from` and before the merge timestamp
  (`CreatedNodesScope`). When the scope is a window of created nodes, a migration of branch-local or
  branch-agnostic data and a relationship removal run on every node (`MigrationScopeSelector`): the
  graph merge copies neither branch-local nor branch-agnostic data to the nodes from before the window,
  and a node from before the window can gain a peer inside it.

Before the first step that saves the schema, `SchemaVertexMetadataRepository.copy_previous_metadata`
copies `updated_at` and `updated_by` into `previous_updated_at` and `previous_updated_by` on every
schema vertex and on its attribute and relationship vertices, because a schema save stamps a schema
vertex without keeping its previous value (see
[Merge Failure Recovery](merge-failure-recovery.md#the-invariants-recovery-depends-on)).

`SchemaReplayStepRunner.run` sets the step to `running` with its timestamp before any graph write,
then:

- for a step that saves the schema, `SchemaCandidateSaver` builds the candidate again from the registry
  schema of the target branch, which holds the IDs that the step before it saved, and calls the schema
  update with `manage_rollback=False`;
- for a step that only migrates, `StepMigrator` runs the migrations of the planned candidate from the
  planned origin schema, and nothing when the candidate has no migration.

The migrations report to the step: one migration record for each migration, linked to the
operations of the step's schema change at the stored positions of its causes. The runner then sets
the step to `applied`. It validates no constraint and never rolls back.

A failed step raises `MergeSchemaStepFailedError`, which names the schema change and the part that
failed: the save of the schema, the write of its status, its migrations, or `the migration <name>` on
its schema path when a migration record of the step is `failed` or `running`. The text of the error
that the step raised is not in it. The error holds the timestamp of each step that started.

## The final check

After the last step, the applier calls `MergeFinalCheck.check`. It validates the difference between the
schema of the default branch at `branched_from` and its schema after the last step, which holds the
schema changes of both sides, on every node of the default branch, with
`enforce_update_support=False`. It stores one validation record for each outcome under the
application, with no edge from an operation, then raises `MergeFinalCheckFailedError` when a
validation did not pass. When the validations cannot run or their outcomes cannot be stored, it raises
`MergeSchemaStepFailedError`. Both errors hold the timestamp of each step that ran.

## The copies

After the final check, the applier calls `MergeCompletion.complete`. Under the global schema lock, it
reads the next version of the default branch and calls `complete_merge_application`, which writes in one
statement:

- one applied schema change on the default branch for each `branch_on_default` step that ran, with the
  operations that the step applied, numbered from 0, and a summary built from them. Its `created_at`
  and `applied_at` are the timestamp of the step, so the history lists the copies in version order;
  its `source` is the source of the schema change that the step read. The first copy follows the last
  schema change of the default branch, and each next copy follows the one before it;
- each such step moves from the branch's schema change to its copy, and each edge to a migration record
  of the step moves from the branch's operation to the operation of the copy;
- the application becomes `applied`.

A `default_on_branch` step, and a step with no operation, stays linked to the schema change that it
read. `left_out_operations` of a step keeps the operations it did not apply, as its schema change
holds them. The step stores them as one JSON text, in which the `value` and `previous_value` of each
operation are JSON values.

## Statuses of a merge application and its steps

| Moment | Application | Steps |
| --- | --- | --- |
| The gate passes with steps | `running` | `waiting`, or `skipped` |
| The gate refuses | `refused`, with the refusal text | `waiting` becomes `not_reached`, `skipped` stays `skipped`, or no steps |
| A step starts and ends | | `running` with `at`, then `applied` |
| The completion writes the copies | `applied` | |
| An error after acceptance and before the first write, or an error that the recorder of a refused merge does not handle | `rolled_back`, or `failed` when the rollback did not complete, with the text of `MergeFailedError` | `not_reached` |
| A failure after the first write, rollback complete | `rolled_back` | `running` becomes `failed`, `waiting` becomes `not_reached`, `applied` becomes `rolled_back` |
| A failure after the first write, rollback incomplete | `failed` | as above, but `applied` stays `applied` |

The migration records of a closed step follow the same rule: `waiting` becomes `cancelled`, `running`
becomes `failed` with the error added, and `applied` becomes `rolled_back` only with `rolled_back`.
For an accepted plan with steps, failure to create the application or write a step status stops the
merge. The migration records are best effort, as for a load.

`InfrahubSchemaChangeMergeApplication(source_branch)` returns the latest merge application of a
branch, whatever its status and the branch of the request. While a branch of that name exists, a
merge from before its creation is left out, because it belongs to an earlier branch of the same
name. A branch being deleted counts as absent. `MergeApplicationRepository.get_latest_merge_summary`
reads the application without its steps. If a new merge deletes that application before GraphQL
reads `steps` or `final_validations`, the field raises `ServiceUnavailableError`. An existing
application with no steps returns a step count of zero.

## When a merge fails

`BranchMergeOrchestrator._roll_back` reads the application of the merge by the source branch and the
merge timestamp. If that read fails after a step may have started, the merge needs recovery because
the step timestamps may be missing. If the read fails before any step could have started, rollback
covers the merge timestamp alone and leaves any application as it is. When the read succeeds,
rollback also covers each started step's timestamp, taken from the error when available or from
the stored steps.

`MergeRollbackHandler.rollback` runs in this order:

1. Under the global schema lock, it reverts the graph, realigns the default branch schema, and
   closes any open application. The `GraphReverter` of a merge is `DiffMerger`: `revert` writes nothing
   when the graph merge did not begin to write (`has_started`), and the handler then leaves the schema
   as it is. For a refusal before the first write, `build_failed_merge_application`
   supplies `refused` and the refusal message. An application the gate already closed stays
   `refused`. For other failures the closer uses `rolled_back`, first deleting any copies with
   `undo_merge_completion` so no schema load takes a version after a copy that the undo deletes.
2. `MergeStateRestorer.restore` restores the `branched_from` of the source branch and sets it to `OPEN`,
   then lifts the write protection. While the branch is not `OPEN`, the protection keeps every write off
   the reverted default branch, so a recovery never reverts a user's write.

When the revert, the realignment, the undo or the close fails, the rollback is incomplete, and the branch
keeps its merge status. The handler then closes the application as `failed`, best effort; a close as
`failed` deletes no copy, so the copies that the undo did not delete stay: all of them when the revert, the
realignment or the undo failed before it deleted any, none when only the close after the undo failed. When the
write of `OPEN` fails, the rollback is incomplete too, and the application keeps the status that its close
under the lock gave it. When only the lift of the write protection fails, the rollback is complete: the error is
logged, and the periodic scan lifts the protection once the merge has released the merge lock, because no
branch is `MERGING` or `MERGE_FAILED`. After an
incomplete rollback, or a failed read of the application after a step may have started, the merge sets
the branch to `MERGE_FAILED` and the write protection to `MERGE_FAILED` before it returns, while the merge
flow still holds the merge lock. `infrahub recover merge` then finds the branch without `--force` and
closes the application (see [Merge Failure Recovery](merge-failure-recovery.md)). When that status write
fails too, the branch stays `MERGING` with no merge lock held, and only `infrahub recover merge --force`
finds it.

`MergeApplicationCloser.close` is the one place that decides how the application of a merge that did not
end is closed, for the merge, the detection of a stopped worker and the recovery: as `failed`, it closes
a `running` or `applied` application; as `rolled_back` or `refused`, it also closes a `failed` one, and
deletes the copies first when the application is `applied` or `failed`. It leaves any other application
as it is.

The user reads `MergeFailedError`, for a failure after the first write:
`Failed to merge branch '<name>'[: <reason>]. <advice>`. The reason is given only for a failed graph
merge, step or final check: for the graph merge, `GRAPH_MERGE_FAILED_REASON`, which `GraphMerger`
sets on its `MergeFailedError` and which points to the task log of the merge for the error; for a
step or the final check, the text of `MergeSchemaStepFailedError` or `MergeFinalCheckFailedError`.
The text of any other error is left out, because it can hold a value of a node or a message of the
database. The
advice is `The merge was rolled back and the default branch is unchanged. Fix the cause and merge
again.`, or, when the rollback did not complete,
``The merge could not be rolled back. An administrator runs `infrahub recover merge`, or `infrahub recover merge --force` when it finds nothing to recover.``

An error raised before `GraphMerger.merge` returns, other than the failure of the graph merge itself,
and a cancellation keep their own text: a refusal reaches the user as it is.

## Known limits

- **A name that the default branch used again.** The default branch removes or renames an attribute
  after the branch was created, then adds another one with the same name. The migrations of the
  first schema change run on the nodes that the branch changed, which already hold the later
  attribute, so these nodes lose its value. When the first schema change renamed the attribute, the
  renamed attribute of these nodes can hold the value of the later one.
- **Node of a branch-agnostic kind created on the branch.** It does not get an attribute that the
  default branch added to its kind after the branch was created, because the diff of the branch does
  not list it.
- **Name of a removed kind.** The merge is refused when a branch removed a kind and gave its name to
  another kind in a later load. [A rebase has the same limit](schema-change-rebase.md#known-limits),
  with the three loads that are accepted.

## The before-merge result

Read `InfrahubSchemaChangeBeforeMergeResult` on the source branch. Each branch has at most one
`SchemaChangeImpact` of type `before_merge`, independent of its [staged impact](schema-change-staging.md).
`BeforeMergeResultRepository` locks the branch vertex when replacing the result. The same statement
deletes the previous result, its steps, their records, and its data validations. Deleting the branch
also deletes the result.

The gate and the background calculation share components in `core/schema_change/before_merge/`.

- `BeforeMergeReader` reads the plan, conflict selections, staged change, rename refusals, and
  migration scopes. Its caller gives the time of the reading: the merge timestamp for the gate, and the
  end time of the diff for the background calculation. [The plan](#the-plan) is made at that time, the
  window of created nodes ends at it, and the result stores it as `calculated_at`. If the plan has a
  final schema it also reads the data constraints and any conflicted fields they need. The result gives
  counts for rename refusals. The merge error can list node IDs.
- `BeforeMergeStepValidator` validates `branch_on_default` steps with operations and a candidate,
  then the data constraints if the plan has a final schema. An `ERROR` outcome blocks the
  merge and sets any affected step to `WOULD_FAIL`. The calculation still records the outcome in a
  `DONE` result. `BeforeMergeRecordBuilder` omits the checker's error text.
- `BeforeMergeNodeIdReader` resolves the scopes for [migration counts](schema-change-recording.md#the-counts-of-a-planned-migration).
  `BeforeMergeMigrationCounter` counts both directions, excluding `conflict` and `not_checked` steps.

The gate checks current data under the global graph and diff locks, without the calculation lock.
`MergeValidationRecorder` resolves node IDs and counts migrations only when the validations complete
and refuse the merge. It then uses `store_done` to replace the branch's result, even a running one.
Acceptance and refusals before validation leave the result untouched. A data constraint refusal directs
reviewers to the saved result. If a recoverable database error interrupts lookup, counting, or
storage, or a source record is missing, the recorder logs the error
(`merge.schema_gate.result_not_stored`) and saves no partial result.
The refusal then says `The details could not be saved. Run the pre-merge checks again.`

If data validation raises after a step validation has failed, the gate records the step refusal
with the same advice about missing details and saves no result. Any other validation exception
stops the merge with `ImpactValidationError` before it records a result or an application.

### Background calculation

The proposed change pipeline requests a calculation for `ALL` and `SCHEMA` even with an empty diff,
unless a Git merge conflict on a synchronized branch stops the pipeline at the repository checks.
If the requester refuses the source branch, for example when its status is `MERGE_FAILED`,
`_request_pre_merge_checks` logs a warning and the pipeline continues without a calculation.
For `ALL`, the request is the last step of the pipeline. Any other error from the request fails the
pipeline run after the pipeline has submitted every other check.
The pipeline creates no Schema Integrity validator or check. Migration 087 deletes their records.
The deprecated kinds `CoreSchemaValidator` and `CoreSchemaCheck` remain in the schema so that
generated SDK modules can still import their protocols.

The pipeline and `SchemaChangeBeforeMergeResultCalculate` call `BeforeMergeResultRequester`. The
mutation uses the branch of the GraphQL request. A branch that is merging, or whose calculation
waits or runs, gets no new task. Only open branches and branches awaiting a rebase can start a calculation.
The request locks the branch, checks its status and verifies that the result ID still matches what
it read, including the case where no result exists. Only the request that reserves the new record,
stored with the status `waiting`, submits `calculate_before_merge_result`. A concurrent request that
loses the reservation reads the winning record. Its task ID can still be null during submission.

The request submits the run with the tag of the branch and the node tag of each proposed change that
is open on the branch (`proposed_change/open_reader.py::OpenProposedChangeReader`), so
`InfrahubTask(related_node__ids: ...)` returns the run for those proposed changes. Both are creation
tags, and the calculation never updates the tags of its run. The request reads the proposed changes
before it reserves the record. A calculation that a request reuses keeps the tags of its
submission, so a proposed change opened after the submission is not related to it.

`BeforeMergeCalculationRunner` holds a renewable lock named for the branch in
`schema-change-before-merge-result`. It starts only a record that is still `waiting`. It writes
`stage` before updating the diff, reading the branch and its schema, validating, counting
migrations, and storing the impact. The first stage write sets the status to `running`. Each write
matches only the original ID. If the merge or a later request replaces it, the next stage write
returns false and the runner stops. Completion and failure clear `stage`.

The runner refreshes both schemas before updating the diff so the parser recognizes new
relationships. The update takes its own lock. A request that finds a diff update running waits for it
and returns its diff, which ends before a change made while that update ran. When the diff ends before
the runner requested it, the runner updates the diff once more (`BranchDiffUpdateRequester`, which the
rebase of a branch also uses), so the diff and the plan cover a change made before the calculation
started. The runner then holds the diff lock while it reads the plan at the end time of the diff and
resolves node IDs. After releasing it the runner validates and
counts even when the plan contains refusals. It checks eligible steps before a refused step, marks that
step `conflict`, and leaves later unchecked steps `not_checked`. A failed node ID lookup marks the
calculation `FAILED` with the read stage message. A validation that raises does the same with the
validation message.

The diff lock has no expiry. If a worker stops while holding it, `clean_up_deadlocks` can remove
it once the worker is inactive and the lock is older than `cache.clean_up_deadlocks_interval_mins`.

A record stays `waiting` until a worker starts it, however long that takes, and the query returns
it as `WAITING`. A request made within `main.merge_failure_grace_period_seconds` of the first
request starts nothing. A later request replaces the waiting record and submits a new task, and the
worker that later starts the replaced task finds another ID and stops. A `running` calculation runs
while its lock is held. The lock expires after
`SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS` without renewal.

When polling suggests a stopped worker, `BeforeMergeResultReader` reads the
record again through the same repository and read-only session. A worker can finish and release
the lock between the first read and the lock check. The query returns the latest record if it
changed, including a new stage or a replacement, and null if it disappeared. Only an unchanged
running record yields an inferred `FAILED` response. The query writes nothing. A replica can
still return stale data.

### Reading a completed result

Check `refusals`, the steps, and `data_validations` even when the status is `DONE`. A refusal, a
`conflict` step, or a validation that did not pass blocks the merge. The result lists a staged
schema change and rename refusals outside the steps. Data conflicts are a separate check.
`merge_application` reads the latest merge application of the branch, including its final
validations. A rollback leaves the pre-merge result intact.

`out_of_date` compares the schema hashes and latest applied versions of both branches,
`branched_from` and the staged schema change ID with those that the result stores. The stored hashes
and versions are those at the time of the reading, so a schema change that either branch applied
after that time sets it. If those still match, it compares the hash of the selected sides of schema
conflicts. Data changes alone leave it unchanged, so a result with `out_of_date` set to false can still
have stale counts.

`data_changed` tells whether the source branch or the default branch changed branch-aware data
after `calculated_at`, so a request that reuses a `waiting` or `running` calculation still
shows a later data change. `calculated_at` of a completed result is the end time of the diff
that the calculation updated, so a change that the diff does not hold also sets it
([Data changes after a pre-merge result](schema-change-data-changed.md#data-changes-after-a-pre-merge-result)).

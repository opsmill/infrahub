# Schema Changes at Merge

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-staging.md](schema-change-staging.md), [merge-schema-checks.md](merge-schema-checks.md), [merge-failure-recovery.md](merge-failure-recovery.md), [branch-status.md](branch-status.md), [schema-change-causes.md](schema-change-causes.md)

A merge applies the stored schema changes of both branches one at a time, in version order, after a
graph merge that leaves out the vertices that store the schema. It records each merge as an
application of type `merge` on the default branch, with one step for each schema change, and gives the
default branch a copy of each schema change of the branch that it applied. The records, their edges
and their reads are in [Schema Changes](schema-changes.md).

The code is in `core/merge/` (`schema_gate.py`, `schema_plan_builder.py`, `before_merge_check.py`,
`schema_step_applier.py`, `schema_vertex_metadata.py`), in `core/schema_change/replay/` (the planner,
its deciders, the step runner and the validation runner) and in
`core/schema_change/merge_application_repository.py::MergeApplicationRepository`, which writes and reads
the application of a merge, its steps, its validation records and its copies.

## The order of a merge

`core/merge/orchestrator.py::BranchMergeOrchestrator.merge` runs:

1. `MergeStartGate.block_writes` sets the write protection, which refuses writes to the default branch and
   branch creations until the merge ends (see [Branch Status](branch-status.md)).
2. Under the global graph lock, the merge captures the state that a rollback restores, sets the branch
   to `MERGING` with `merge_started_at`, and calls `GraphMerger.merge` with the merge timestamp. The
   merge holds the lock until items 3 and 4 and the read of the IPAM details end, and, when the merge
   fails, until its rollback ends, so no schema load and no rebase runs between two steps or before the
   rollback removes what the steps saved.
3. `GraphMerger.merge` updates the diff and runs `MergeSchemaGate.check` under the diff lock. If the
   gate returns violations of data constraints, `GraphMerger` raises `MergeConstraintsViolatedError`.
   Otherwise it calls `DiffMerger.merge_graph` with `excluded_kinds=INTERNAL_SCHEMA_NODE_KINDS`.
   The vertices of `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and `SchemaRelationship` get no
   edge and no metadata.
   The bulk merge queries skip a vertex by its `kind`, because they read the open edges of the branch
   and not the diff: the diff holds no node for a schema property that the branch changed and then
   set back, and the branch still has an open edge for it.
4. `MergeSchemaStepApplier.apply` runs the steps, the final check and the completion.
5. The merge reads the IPAM details, releases the global graph lock, sets the branch to `MERGED` and
   lifts the write protection.

Any error after the capture of step 2 goes to the rollback of the merge (see
[When a merge fails](#when-a-merge-fails)).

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

`MergeSchemaPlanBuilder.build` reads, in one query, the applied schema changes of the branch and those
that the default branch applied after the branch's `branched_from`. When neither side holds one,
the plan has no step and ends with the current schema of the default branch. Otherwise the builder
loads the ancestor schema at `branched_from` and calls `SchemaReplayPlanner.plan`.

The builder reads conflict selections once. It resolves selections on elements of the ancestor
schema for replay and hashes selections on elements of either current schema for freshness.
The background worker uses `BranchSchemaReader` to refresh stale registry entries and copy each
schema under the local schema lock. The merge uses the registry it refreshed before the diff lock.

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
processing becomes the refusal text of the step. The steps after a refused step are not checked, and
the plan then has no final schema.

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

## The checks before the first write

`MergeSchemaGate.check` deletes the applications of earlier merges of the branch that are not
`applied`, in batches of `SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE`. It calculates and stores
[the before-merge result](#the-before-merge-result), then checks for refusals in this order.

1. The gate checks for a step that the planner refused.
2. `RenamedFieldChangeDetector.detect` refuses the merge when one side renamed an attribute or a
   relationship and the other side changed its value, from the stored diff of the branch and with no
   query on the nodes. The text lists the first `SCHEMA_CHANGE_RENAMED_FIELD_REFUSAL_MAX_LISTED_NODES`
   node IDs and the total. `RenamedKindNodeChangeDetector.detect` runs next, and the gate refuses
   with the refusals of both: when one side renamed a kind, it reads with one query
   (`KindNodeChangesQuery`) the nodes of that kind that were on the default branch at `branched_from`
   and whose node vertex has an edge that the other side wrote. The nodes of a renamed kind are those
   of the kind, of the kinds that inherit from it and of the profile and template kinds of each of
   them (`SchemaBranch.get_dependent_kinds`), as the schema of the default branch at `branched_from`
   names them, because the migration of the rename moves all of them; one refusal per renamed kind counts them together. When the branch renamed the kind,
   every `IS_PART_OF` and `IS_RELATED` edge and every active `HAS_ATTRIBUTE` edge that the default
   branch wrote after `branched_from` counts: the graph merge moves the node to a new vertex and
   leaves those edges on the old one. A deleted `HAS_ATTRIBUTE` edge does not count, because only a
   schema change removes an attribute, and the merge applies that schema change to the new vertex
   too. When the default branch renamed the kind, only an active `HAS_ATTRIBUTE` edge of the
   branch counts, because the merge carries the branch's other changes of the node. A new value of an
   attribute changes only the attribute's vertex, which both node vertices share, so it never counts.
   An active edge that has an end never counts either: the same side removed the peer or the attribute
   that the edge added, so a peer or an attribute that one side added and then removed refuses nothing.
   The diff cannot answer this: its default branch side covers only the fields that the branch
   changed. The query starts from the nodes of the renamed kinds through the `Node(kind)` index, so
   its cost follows the size of those kinds, which the migration of the rename reads anyway, and not
   the number of edges that any branch wrote since `branched_from`.
3. The data conflict gate of the entry point refuses the merge for a conflict of the diff:
   `RefuseEveryConflictGate` for a merge without a proposed change, `RefuseUnresolvedConflictGate` for
   the merge of a proposed change.
4. A `would_fail` step refuses the merge.

If these checks pass, the gate returns the plan and the data constraint result. For a plan with
steps, it first creates a `running` merge application with one step per planned step, `skipped` when
the step applies no operation and `waiting` otherwise. A plan with no steps still has a pre-merge
result but no merge application.

A refused step, a rename refusal, or a failed step validation raises
`MergeSchemaChangesRefusedError`, a `MergeRefusedError`. The gate stores the application as `refused`
with the error text. Steps become `not_reached` and a `skipped` step stays `skipped`. Each line for
a step starts with `Schema change '<summary>' (version <n>):` and a space. Rename refusals belong to
no step. A failed validation names its constraint, the element it checks, its total of failing
nodes and its causes, and the text then ends with
`Fix the objects that fail these validations, and merge again.`. The text holds no value of a node
and no error of a validation. The gate builds the text. A database error while the gate stores the refused
application is logged with its traceback (`merge.schema_gate.refused_application_not_created` or
`merge.schema_gate.refused_application_not_closed`) and does not replace the refusal. When the close fails, or the
create fails after it stored the application, the rollback of the merge reads the application and closes it as
`refused` with the text of the refusal (see [When a merge fails](#when-a-merge-fails)). When that read or that close
fails too, the application stays `running` or `failed`, and the next check of the same source branch deletes it, as
it deletes any application that is not applied. A data conflict raises the error of the conflict gate
and stores no application.

Which constraints the gate runs, and in which view, is in
[Schema Checks at Merge and Rebase](merge-schema-checks.md).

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

- a step that saves the schema builds its candidate again from the registry schema of the default
  branch, which holds the IDs that the step before it saved, and calls the schema update with
  `manage_rollback=False`;
- a step that only migrates runs the migrations of its planned candidate from its planned origin
  schema.

The migrations report to the step: one migration record for each migration, linked to the
operations of the step's schema change at the stored positions of its causes. The runner then sets
the step to `applied`. It validates no constraint and never rolls back.

A failed step raises `MergeSchemaStepFailedError`, which names the schema change and the part that
failed: the save of the schema, the write of its status, its migrations, or `the migration <name>` on
its schema path when a migration record of the step is `failed` or `running`. The text of the error
that the step raised is not in it. The error holds the timestamp of each step that started.

## The final check

After the last step, the applier validates the difference between the schema of the default branch at
`branched_from` and its schema after the last step, which holds the schema changes of both sides, on
every node of the default branch, with `enforce_update_support=False`. It stores one validation
record for each outcome under the application, with no edge from an operation, then raises
`MergeFinalCheckFailedError` when a validation did not pass.

## The copies

`complete_merge_application` runs under the global schema lock, with the next version of the default
branch, in one statement:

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
| The gate passes | `running` | `waiting`, or `skipped` |
| The gate refuses | `refused`, with the refusal text | `not_reached`; `skipped` stays |
| A step starts and ends | | `running` with `at`, then `applied` |
| The completion writes the copies | `applied` | |
| The data diff constraints refuse the merge after the gate | `refused`, with a fixed text | `not_reached` |
| Another error after the gate and before the first write | `rolled_back`, or `failed` when the rollback did not complete, with the text of `MergeFailedError` | `not_reached` |
| A failure after the first write, rollback complete | `rolled_back` | `running` becomes `failed`, `waiting` becomes `not_reached`, `applied` becomes `rolled_back` |
| A failure after the first write, rollback incomplete | `failed` | as above, but `applied` stays `applied` |

The migration records of a closed step follow the same rule: `waiting` becomes `cancelled`, `running`
becomes `failed` with the error added, and `applied` becomes `rolled_back` only with `rolled_back`.
The application creation and the step status writes are required: when one fails, the merge fails.
The migration records are best effort, as for a load.

`InfrahubSchemaChangeMergeApplication(source_branch)` returns the latest merge application of a
branch, whatever its status and the branch of the request. While a branch of that name exists, a
merge from before its creation is left out, because it belongs to an earlier branch of the same
name. A branch that is being deleted counts as no branch.
`MergeApplicationRepository.get_latest_merge_application` applies this rule.

## When a merge fails

`BranchMergeOrchestrator._roll_back` reads the application of the merge by the source branch and the
merge timestamp. When the read fails after a step may have started, which is when the gate stored an
application and `GraphMerger.merge` returned, the merge is not rolled back. When the read fails before any
step can have started, the merge is rolled back at the merge timestamp alone, and the application, if the
gate stored one, stays `running` until the next merge of the branch deletes it. Otherwise the rollback
covers the merge timestamp and the timestamp of each step that started, taken from the error when it holds
them, else from the stored steps.

`MergeRollbackHandler.rollback` runs in this order:

1. Under the global schema lock, it reverts the graph, realigns the schema of the default branch, and
   closes the application with `MergeApplicationCloser`: as `refused` for a refusal before the first
   write, with the text of `MergeSchemaChangesRefusedError` or, for another refusal, a fixed text
   (`build_failed_merge_application`), and as `rolled_back` otherwise. The closer first deletes the copies with `undo_merge_completion`
   when the application is `applied`, so no schema load takes a version after a copy that the undo deletes.
2. It sets the branch to `OPEN`, then lifts the write protection. While the branch is not `OPEN`, the
   protection keeps every write off the reverted default branch, so a recovery never reverts a user's write.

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

## The before-merge result

Read `InfrahubSchemaChangeBeforeMergeResult` on the source branch. Each branch has at most one
`SchemaChangeImpact` of type `before_merge`, independent of its [staged impact](schema-change-staging.md).
`BeforeMergeResultRepository` locks the branch vertex when replacing the result. The same statement
deletes the previous result, its steps, their records, and its data validations. Deleting the branch
also deletes the result.

Both the merge gate and the background calculation use these components in
`core/schema_change/before_merge/`.

1. `BeforeMergeReader` gets the plan and its conflict selections from `MergeSchemaPlanBuilder`,
   then reads the rename refusals, staged schema change and migration scopes. It fetches node IDs
   only for directions with migrations that use them. If the plan has a final schema, it also reads the
   constraints of the data diff and the conflicted fields. The result lists rename refusals with
   counts only. The merge error can list node IDs.
2. `BeforeMergeStepValidator` validates the `branch_on_default` steps with operations and a candidate,
   including those before a refused step. A refused step is `conflict`, with its reason in `error`.
   Later unchecked steps are `not_checked`. A `default_on_branch` step runs no validation. The
   validator checks the data constraints against the final schema when there is one.
3. `BeforeMergeMigrationCounter` [counts the migrations](schema-change-recording.md#the-counts-of-a-planned-migration)
   in both directions, excluding `conflict` and `not_checked` steps.

The merge recalculates all three parts under the global graph lock and the diff lock. It takes no
calculation lock and writes no stage. `store_done` replaces the result with a completed one before
the gate raises any refusal. A database error on that write is logged and leaves the merge decision
unchanged. A data constraint refusal directs reviewers to the stored result or reports that
the details could not be saved. If a checker returns an error among its outcomes, the gate
uses those outcomes to decide the refusal. The background calculation reports a failed
calculation in that case.

### Background calculation

The proposed change pipeline requests a calculation for `ALL` and `SCHEMA` even with an empty diff,
unless a Git merge conflict on a synchronized branch stops the pipeline at the repository checks.
The pipeline and `SchemaChangeBeforeMergeResultCalculate` call `BeforeMergeResultRequester`. The
mutation uses the branch of the GraphQL request. A branch that is merging or already has a running
calculation gets no new task. Only open branches and branches awaiting a rebase can start a calculation.
The request locks the branch, checks its status and verifies that the result ID still matches what
it read, including the case where no result exists. Only the request that reserves the new running
record submits `calculate_before_merge_result`. A concurrent request that loses the reservation
reads the winning record. Its task ID can still be null during submission.

`BeforeMergeCalculationRunner` holds a renewable lock named for the branch in
`schema-change-before-merge-result`. It writes `stage` before updating the diff, reading the branch
and its schema, validating, counting migrations, and storing the impact. Each write matches only
the original running ID. If the merge or a later request replaces it, the next stage write returns
false and the runner stops. Completion and failure clear `stage`.

The runner refreshes the default and source branch schemas before updating the diff so that the
diff parser recognizes new relationships. The diff update takes its own lock. The runner then takes
the diff lock for the reader alone and releases it before validation and counting. A merge can wait
for the update or the read. The diff lock has no expiry. If a worker stops while holding it,
`clean_up_deadlocks` can remove it once the worker is inactive and the lock is older than
`cache.clean_up_deadlocks_interval_mins`.

While the record waits for a worker, `BeforeMergeCalculationStateReader` allows
`main.merge_failure_grace_period_seconds` from the request. A late worker records failure and stops.
After the waiting stage, the calculation runs while its lock is held. The lock expires after
`SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS` without renewal. The query reports a missed
start or a stopped worker as `FAILED` without writing to the record. It first reads the record again
from the writer in case the worker finished and released the lock between the two checks.

### Reading a completed result

Check `refusals`, the steps, and `data_validations` even when the status is `DONE`. A refusal, a
`conflict` step, or a validation that did not pass blocks the merge. The result lists a staged
schema change and rename refusals outside the steps. Data conflicts are a separate check.
`merge_application` reads the latest merge application of the branch, including its final
validations. A rollback leaves the pre-merge result intact.

`out_of_date` compares the schema hashes and latest applied versions of both branches,
`branched_from` and the staged schema change ID. If those still match, it compares the hash of
the selected sides of schema conflicts. Data changes alone leave it unchanged,
so a result with `out_of_date` set to false can still have stale counts.

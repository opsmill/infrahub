# Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [database-schema.md](database-schema.md), [query-pattern.md](query-pattern.md), [graphql-execution.md](graphql-execution.md), [async-tasks.md](async-tasks.md)

Every schema load and every dropdown or enum mutation that changes the schema of a branch stores a
schema change: the list of operations it made, the time Infrahub applied it to the branch, and the
status of each migration it ran, linked to the operations that caused it. The `InfrahubSchemaChange`
GraphQL query returns them, one branch at a time. The code and its Cypher are in
`backend/infrahub/core/schema_change/`, and the GraphQL types, loaders and resolvers in the
`schema_change.py` modules of `backend/infrahub/graphql/`. How a merge applies the schema changes of
both branches, and what it records, is in [Schema Changes at Merge](schema-change-merge.md). How a
load, a check and a mutation build their operations and their schema is in
[Schema Change Candidates](schema-change-candidates.md). How the
causes of a migration are calculated is in [Schema Change Causes](schema-change-causes.md); read it
before adding or changing a step of schema processing.

## The records and their edges

The seven records are frozen dataclasses (`core/schema_change/models.py`). They are not schema nodes
and not `StandardNode` vertices: the generic node API does not read them, a branch does not version
them, and no record has an edge to `Root`, because every query reaches a record through its schema
change, its application, its step or its impact.

```text
(SchemaChange)-[:SCHEMA_CHANGE_HAS_OPERATION]->(SchemaChangeOperation)
(SchemaChange)-[:SCHEMA_CHANGE_HAS_PARENT]->(SchemaChange)
(SchemaChange)-[:SCHEMA_CHANGE_HAS_STEP]->(SchemaChangeStep)
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_STEP]->(SchemaChangeStep)
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_STEP]->(SchemaChangeStep)
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_SCHEMA_CHANGE]->(SchemaChange)
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_MIGRATION]->(SchemaChangeMigration)
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_VALIDATION]->(SchemaChangeValidation)
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_VALIDATION]->(SchemaChangeValidation)
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_MIGRATION {cause}]->(SchemaChangeMigration)
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_VALIDATION {cause}]->(SchemaChangeValidation)
```

- `SchemaChange`: the branch name as a `branch` property, the status, the source, the version, the
  summary, the operation format version, and `applied_at`. The source is `user` for a schema load
  or a dropdown or enum mutation, `core_schema_update` for the core schema update of an upgrade, and
  `upgrade` for the schema changes that the rebase of a branch open at the upgrade stores; a copy that
  a merge writes takes the source of the schema change it copies. A vertex without the property reads
  as `user`. A `staged` schema change is stored and not applied: it has no version, no parent, no
  `applied_at`, no step, and no application. Staging replaces the one the branch holds
  ([The staged schema change and its impact](#the-staged-schema-change-and-its-impact)). The name,
  `<version in five digits>_<summary>`, is calculated when the GraphQL resolver reads it, and is the
  summary alone without a version.
- `SchemaChangeOperation`: one operation, at a `position` from 0. `value` and `previous_value` are
  JSON text, so the JSON value `null` stays apart from a field that is not set. No field holds a
  vertex ID.
- `SchemaChangeApplication`: one load or merge that applied schema changes to `branch`, with
  `application_type` (`load` or `merge`; `rebase` and `apply` exist and no code writes them), `at`,
  the error, and for a merge `source_branch`. A load's `at` is the timestamp of its writes; a merge's
  is the merge timestamp and its `branch` is the default branch. `branch_schema_changed_at` is for an
  `apply`, the application of a staged schema change, and is not set on a load or a merge.
- `SchemaChangeStep`: one schema change inside an application or an impact, at a `position` from 0,
  with a `direction` (`direct` for the one step of a load), a status, `at` (the timestamp of every
  graph write of the step, set when it starts), the summary and the ID of the schema change it read
  (`source_schema_change_id`), the operations it left out as JSON text (`left_out_operations`, `[]`
  when none), and the error. The summary and the ID stay when the edge from the schema change goes.
  Each entry of `left_out_operations` holds the `position` of the operation in its schema change,
  the `operation` and the `reason`. Inside an entry, `value` and `previous_value` are JSON values,
  not JSON text, and an operation that was given no `value` or `previous_value` has no such key, so
  the JSON value `null` stays apart from a field that is not set.
- `SchemaChangeMigration`: one migration of a step, identified by its `position` in the list of
  migrations, because two migrations of one load can have the same name and schema path. The schema
  path is stored as its parts, without the schema ID. `kind_counts` is JSON text: for a `planned`
  record of an impact, one entry for each kind with the number of nodes the migration would change
  (`node_count`) and the number of values it would delete (`deleted_count`), ordered by kind; `[]`
  for every other record. `SchemaMigration.count_changes` calculates the entries: a kind that
  several queries of the migration select gets the highest node count of them and the sum of their
  deleted counts. It counts each migration on the graph as it is before any write. A migration that
  selects nodes by a kind or a name that an earlier migration of the same schema change writes is
  therefore counted before that write: when a schema change renames a kind and removes an attribute
  of it, the removal is counted on the new kind, which no node has yet, and has no entry.
- `SchemaChangeValidation`: one constraint validated on one schema path, with its result (`passed`,
  `failed` or `error`), the error, `failing_nodes_total`, and at most
  `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` node IDs, each with the detail that the checker
  reported. The final check of a merge writes them under its application, and the completion of an
  impact under the step of the impact.
- `SchemaChangeImpact`: what schema changes would run on a branch, calculated without applying them,
  with an `impact_type` (`staged`; `before_merge` exists and no code writes it) and a `status`
  (`running`, `done`, or `failed`). Its fields and the writes that set them are under
  [The staged schema change and its impact](#the-staged-schema-change-and-its-impact).
- `SCHEMA_OPERATION_CAUSED_MIGRATION` and `SCHEMA_OPERATION_CAUSED_VALIDATION`: from an operation to a
  record of a step of the same schema change, with `cause` set to `stated` or `derived`; at most one
  edge for each pair. A record can have several, and one with none has no recorded cause. The
  validation records of a merge's final check have none. A merge moves the edges of its migration
  records to the operations of its copies; no other write changes an edge, and the migration records
  of a failed load keep theirs.

The ID of every record is its `uuid` property, a time-ordered UUID that the repository generates,
and the GraphQL `id` of the record. No query reads a Neo4j element ID.

`SchemaChangeRecordSerializer` (`record_serializer.py`) turns a record into the properties a query
writes, and the properties a query returns back into a record. A field that is `None` is a property
that is not set, so a text property keeps any text, the text `NULL` included. A new field is added
to the dataclass, the serializer and the Cypher that reads or writes it.

## Indexes

The range indexes in `core/graph/index.py` cover the property each query starts from. The server
adds every index in that file each time it starts, so an existing database gets them without a
graph migration.

- `SchemaChange(uuid)` and `SchemaChange(branch)`: the reads and writes of one schema change, and
  those of a branch (versions, history, rebase, deletion, and the staging, the read and the discard
  of its staged schema change).
- `SchemaChangeApplication(uuid)` and `SchemaChangeApplication(source_branch)`: the writes of an
  application, and the reads and deletions of the merges of a branch.
- `SchemaChangeStep(uuid)`: the status writes of a step, and the pages of its records.
- `SchemaChangeValidation(uuid)`: the read of the failing nodes of validation records.
- `SchemaChangeImpact(branch)`: the deletion of a branch, and the replacement of the staged impact
  of a branch.
- `SchemaChangeImpact(uuid)`: the read, the completion, the failure, and the task ID write of one
  impact, and the pages of its steps.
- `SchemaChangeMigration(uuid)`: no query starts from it yet.
- The indexes on `from` and on `to` of each edge type of the data graph:
  `staging/data_change_counter.py::DataChangeCountQuery`, which counts the nodes that a branch
  changed after a time. They hold the edges of every branch, so the query stops after a number of
  edges read and then reports that each count is a lower bound.

Operations have no index, because every query reaches them through the edge from their schema
change.

## Why the edges have no `branch` property

The queries that roll back a write, rebase a branch, calculate a diff and delete the data of a
branch select edges by their `branch` property. An edge without one is invisible to them:

- the rollback of a failed load deletes the schema and data it wrote at its timestamp, and leaves
  the records of that load, which then hold the error;
- the rollback of a merge leaves the copies that the merge wrote on the default branch, so the merge
  and the recovery delete them on their own (`undo_merge_completion`);
- the graph merge and the graph rebase neither copy nor change the records; the merge writes its
  copies, and the rebase its changes to the stored operations, through the repositories;
- the branch data deletion loops over `DatabaseEdgeType`, so the edge types of the records are kept
  out of it, in `core/schema_change/enums.py::SchemaChangeEdgeType`.

The branch of a record is the `branch` property of the `SchemaChange` vertex, and the history query
and the branch deletion select by it. An operation and the migration records it caused belong to one
schema change, so the edge between them needs no branch of its own either. A merge application
holds the default branch in `branch` and the merged branch in `source_branch`, which the deletion of
that branch selects by.

## The repository and the reader

`repository.py::SchemaChangeRepository` writes the records of a load and of a rebase, reads the
versions and the applied schema changes, and deletes the records of a branch, with the `Query`
classes of the same module. `merge_application_repository.py::MergeApplicationRepository` writes and
reads those of a merge ([Schema Changes at Merge](schema-change-merge.md)).

- `SchemaChangeCreateQuery`: a schema change, its operations, and one application of type `load` with
  one `direct` step, in one statement.
- `SchemaChangeMigrationCreateQuery`: the migration records of a step, and in the same statement one
  `SCHEMA_OPERATION_CAUSED_MIGRATION` edge for each cause of each record, from the operation of the
  step's schema change at the position of the cause; it raises `QueryError` when the step is not
  stored. A cause whose position is not stored creates no edge and leaves the record as it is,
  because the edges are created inside a subquery that returns nothing.
- `SchemaChangeMigrationStatusUpdateQuery`: the status, the result and the errors of the migration
  records of a step at the positions given.
- `SchemaChangeMarkAppliedQuery` and `SchemaChangeMarkFailedQuery`: the final status of a schema
  change, the step of its load and its application, described under
  [When each status is set](#when-each-status-is-set).
- `SchemaChangeAppliedListQuery` (`list_applied_schema_changes`): for each range of a branch and
  applied times, its applied schema changes with their operations and the highest applied version of
  the branch, in one query. A merge and a rebase read the schema changes of both branches with it.
- `SchemaChangeHighestVersionQuery` and `SchemaChangeHighestVersionAtQuery`: the applied schema
  change with the highest version of a branch, the second one among those whose `applied_at` is at
  or before a time.
- `SchemaChangeDeleteByBranchQuery`: described under [Deleting a branch](#deleting-a-branch).

Each write is one statement. Outside a transaction, a write that Neo4j rejects with a transient
error runs again, with the retry settings of the database. Inside a transaction it does not run
again, because a failed statement aborts the transaction and only its owner can run it again.

`history_reader.py::SchemaChangeHistoryReader` holds the paged reads of the history query, with
`SchemaChangeListQuery`, `SchemaChangeCountQuery`, the subclasses of `RecordPageQuery` (one for the
operations, the steps of a schema change with their applications, the steps of an application, the
steps of an impact, the migration records, the validation records of a step, and those of an
application),
`SchemaChangeFailingNodesQuery`, `SchemaChangeStepSchemaChangeQuery`,
`SchemaChangeImpactRecordKindsQuery`, and
`SchemaOperationMigrationPageQuery`, which `list_operation_migrations` runs for the migration records
that operations caused. An operation has no ID of its own in these reads: `SchemaOperationKey` is the
ID of its schema change and its position. `list_impact_steps` returns a page of the steps of each
impact with their count; an impact without a step has a count of 0, and an impact that is not stored
has no key. `list_validations` takes an optional `constraint_name`: with it, the page and the count
of each step hold only the validation records of that constraint. `list_impact_record_kinds`
returns, for each impact, the kinds that the migration and validation records of its steps name
(`schema_kind`), in alphabetical order; an impact without a record has no kind.
`core/schema_change/factory.py` builds the repositories and the reader.

## The staged schema change and its impact

A staged schema change is a `SchemaChange` with the status `staged`: its operations are stored, and
nothing is applied to the branch. Its impact is a `SchemaChangeImpact` of type `staged`, linked to it
by `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`. The repositories below write and read both. The flow
`schema-change-staged-impact-calculate` calculates the impact
([How the impact of a staged schema change is calculated](#how-the-impact-of-a-staged-schema-change-is-calculated)).
`POST /api/schema/stage` (`api/schema.py::stage_schema`) and the mutation
`SchemaChangeStagedImpactCalculate` submit it through
`staging/calculation_submitter.py::StagedImpactCalculationSubmitter`:

- `stage_schema` stores the staged schema change under the global schema lock, then sends
  `SchemaChangeStagedEvent`, then submits the calculation. The event tells that the schema change is
  stored, so it is sent before the submission and also when the submission raises. Files that
  change nothing, or whose changes give no operation, store nothing and send no event.
- When the submission raises, the submitter sets the impact to `failed` with
  `SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR` and raises the error of the submission. When
  `fail_impact` raises too, that error is logged, the caller still receives the error of the
  submission, and the impact stays `running`; a recalculation replaces it.
- A cancellation of the request does not stop the submission
  (`cancellation.py::finish_despite_cancellation`): the impact has a task or is `failed` before the
  cancellation is raised.
- `SchemaChangeStagedDiscard` sends `SchemaChangeDiscardedEvent` with the ID that
  `discard_staged_schema_change` returns, which is the schema change that the statement deleted.

`SchemaChangeRepository` (`StagedSchemaChangeReader` is the protocol of the read):

- `stage_schema_change` (`SchemaChangeStageQuery`): in one statement, deletes the staged schema
  change that the branch holds, then creates the new one (source `user`, the summary built from its
  operations), its operations, and a `running` impact linked to it. The deletion takes the
  operations of the replaced schema change, its impact with the step and records of the impact, and
  each `apply` application that holds a step of it, with the steps of that application and their
  records. The applied schema changes of the branch and the staged schema change of another branch
  are not matched. It returns the IDs of the new schema change and of the new impact.
- `get_staged_schema_change` (`SchemaChangeStagedQuery`): the staged schema change of a branch with
  its operations in the order of position, and the `at` of a `running` `apply` application that
  holds a step of it, or `None` for that time. A branch with no staged schema change gives `None`.
- `discard_staged_schema_change` (`SchemaChangeStagedDiscardQuery`): in one statement, deletes the
  staged schema change of the branch with what a new staging deletes, and returns the ID of the
  schema change it deleted, or `None`. It deletes nothing when the branch holds no staged schema change, or when a `running` `apply`
  application holds a step of it.

`impact_repository.py::SchemaChangeImpactRepository` (`StagedImpactStore` is its protocol):

- `replace_staged_impact` (`SchemaChangeImpactReplaceQuery`): deletes the `staged` impact of the
  branch with its step and records, and creates a `running` one linked to the staged schema change.
  When the schema change given is not stored, is of another branch, or is not `staged`, it returns
  `None` and writes nothing.
- `complete_impact` (`SchemaChangeImpactCompleteQuery`): sets the impact to `done` with
  `calculated_at`, `branched_from`, and `schema_hash`. Given a built impact, it stores `schema_diff`
  and one step (direction `direct`, position 0, no `at`, the status given, linked to the impact and
  to the staged schema change), the migration records of the step with the status `planned` and
  their `kind_counts`, and its validation records, each with at most
  `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` failing nodes. Each record gets one cause edge from
  the operation of the staged schema change at the position of each cause; a cause whose position is
  not stored creates no edge. Given invalid operations or a schema error in place of a built impact,
  it stores them, and no step and no `schema_diff`.
- `fail_impact` (`SchemaChangeImpactFailQuery`): sets the impact to `failed` with the error.
- `set_impact_task_id` (`SchemaChangeImpactTaskQuery`): stores the ID of the task that calculates
  the impact as `task_id`.
- `get_impact` and `get_schema_change_impacts`: one impact by its ID, and the impact of each schema
  change of a set by the ID of the schema change.

A new impact holds `calculated_at` (the time it was requested), `calculated_by`, the hash of no
conflict resolution as `resolutions_hash`, no refusal, and no `task_id`.
`invalid_operations` is JSON text, `[]` when none: each entry holds the `position` of the operation
in the staged schema change, the `reason` (`element_removed`, `value_changed`, or `element_exists`),
and `current_value`. `schema_diff` is JSON text and is not set on a record without one.

`complete_impact`, `fail_impact`, and `set_impact_task_id` write only to an impact that is `running`
and still linked to a schema change, and return whether they wrote. Otherwise they write nothing: a
calculation that ends after its staged schema change or its impact was replaced, or after another
statement closed the impact, does not change the records.

The statements of `stage_schema_change`, `discard_staged_schema_change`, `replace_staged_impact`,
`complete_impact`, `fail_impact`, and `set_impact_task_id` first set and remove a property on the
impact, which takes the write lock of the vertex, and read the status or the steps of the impact
only after that. Two statements on one impact therefore run one after the other, and the second
reads what the first committed: a completion that waits behind a failure finds the impact `failed`
and writes nothing, and a replacement that waits behind a completion deletes the step the completion
created.

A statement that writes to a staged schema change and to its impact (`stage_schema_change`,
`discard_staged_schema_change`, `replace_staged_impact`, `complete_impact`) takes the write lock of
the schema change first, then that of the impact, so two of them cannot each wait for the lock that
the other holds. A staging and a discard match the schema change again by its ID after its lock,
because a status read before the wait is not read again: a statement that waited behind one that
set the schema change to `applied` then deletes nothing.

`SchemaChangeImpact.__post_init__` raises `ValueError` for the field combinations that no write
produces:

- A `running` impact with `branched_from`, `schema_hash`, or `schema_diff`;
- A `failed` impact with `schema_diff`;
- `schema_diff` together with `invalid_operations` or `schema_error`;
- `schema_error` together with `invalid_operations`.

`complete_impact` raises `ValueError` before any write when it is given a built impact together with
invalid operations or a schema error, none of the three, a schema error together with invalid
operations, or a built impact that does not hold exactly one step.

### How the impact of a staged schema change is calculated

`staging/calculator.py::StagedImpactCalculator.calculate` runs in the flow
`schema-change-staged-impact-calculate`, and changes neither the schema nor the data of the branch.

- **One calculation runs on a branch at a time.** It holds the lock of the branch in the namespace
  `schema-change-staged-impact`, with a time to live of
  `SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS`, so the lock of a worker that stopped is released.
- **A calculation of a replaced impact stores nothing.** It stops when the impact or the staged
  schema change is not stored, or when `set_impact_task_id` writes nothing, and each later write
  matches a `running` impact only.
- **The schema is the one the database holds.** `BranchSchemaReader` compares the hash of the schema
  in the registry with the stored hash of the branch, because a worker that missed a broadcast holds
  an older schema. When they differ, it reloads the schema, the cached branch and the GraphQL schema
  together (`tasks/registry.py::reload_branch_registry`), under the local schema lock, so no reader
  pairs the new schema with the older hash. The impact stores the hash of the schema it used.
- **Nothing is planned for operations that no longer fit.** `StagedOperationChecker` compares the
  operations with the schema of the branch. With an operation that no longer fits, or a schema that
  is not valid, the impact is completed with the invalid operations or the schema error, and no
  step, because the counts would describe a schema that cannot exist.
- **One step is planned**: a `direct` step from the schema of the branch, with no conflict
  resolution. A step that the planner refuses sets the impact to `failed` with the text of the
  refusal.
- **The validations read the branch as it was isolated, and the migrations are counted at
  `calculated_at`**, the time taken before the branch was read.
  `MigrationImpactCounter` counts each migration on a session of its own, so it refuses a database
  that is a transaction, whose writes those sessions would not read.

When a stage raises an `Exception`, the calculator logs it with the `infrahub.tasks` logger, so the
log of the task holds it, and sets the impact to `failed` with a fixed text that names the stage:
reading the impact, the branch and its schema, checking the operations, planning, running the
validations, counting the migrations, or storing the impact (the
`SCHEMA_CHANGE_STAGED_IMPACT_*_ERROR` constants of `core/schema_change/constants.py`). The impact
never stores the text of the exception, which can hold details of the database. When `fail_impact`
itself raises, `calculate` raises that error and the impact stays `running`; a recalculation
replaces it. A cancellation is not caught, and also leaves the impact `running`.

## How a load records its schema change

`api/schema.py::load_schema` runs `SchemaChangeApplicationRunner.run` in place of calling
`SchemaUpdateCoordinator.execute`, inside the schema lock, after the constraint checks pass and only
when the diff is not empty. A load refused before that point stores nothing.

The schema change, its application and its step are required records, so a load whose schema
change cannot be recorded fails and is rolled back. A merge plans its steps from the applied schema
changes of both branches, and a rebase rewrites the names in them
([What a rebase writes](#what-a-rebase-writes)). The migration records report progress and are best
effort.

1. `SchemaChangeRecorder.start` creates the schema change, one application and its one step, all
   `running`, with the operations, at the timestamp the coordinator then uses for every write. The records take that
   timestamp as their `created_at`, so an applied schema change has `created_at` equal to `applied_at`,
   and a load takes it inside the schema lock, so `created_at` keeps the order of the versions.
   When it fails, the load fails before it changes anything. Once it returns, the runner logs a
   warning for each migration of the candidate that has no cause.
2. The coordinator receives the step ID and puts it in `SchemaApplyMigrationData`. The flow
   `core/migrations/schema/tasks.py::schema_apply_migrations` builds a `MigrationRecorder` with
   `build_migration_recorder`, writing through a database session of its own. The positions sort the
   migrations by phase, then by schema path, then by migration name, because the diff gives them in
   the order of a set; the positions are then the same each time a load runs, and the records list
   in the order the phases run. It creates one `waiting` record for each migration, with the edges
   from the operations that caused it (the `causes` of each migration travel in
   `SchemaApplyMigrationData`), sets a record to
   `running` when its migration starts, and sets it to `applied` or `failed` when that migration
   ends. A record write that fails after its retries is logged, and the migrations go on.
3. `complete` runs as the final step of the coordinator (`SchemaUpdateFinalStep`), after the schema
   is saved and the migrations succeed. It asks `SchemaChangeVersionResolver` for the version and
   the parent and marks the three records `applied`, with `applied_at` equal to the application's
   `at`. When it raises, the coordinator rolls the update back as it does for a failed migration, and
   the load fails. When the schema change, its step, its application or the parent is no longer
   stored, for example
   because the branch was deleted during the load, `mark_applied` returns false and `complete`
   raises `SchemaChangeRecordNotFoundError` (HTTP 422). The two status writes of the repository
   (`mark_applied` and `mark_failed`) each return whether they changed the records, and the
   recorder or the runner decides what a false result means.
4. When the update raises an `Exception`, the coordinator has already rolled back. The runner calls
   `fail` with the text of the error and raises the same exception again.
5. When the load is cancelled (`asyncio.CancelledError`) after `start` returned, the update runs
   to its end in a task that the runner protects with `asyncio.shield`, and the runner waits for
   that task before it raises the cancellation again. The load then ends as any other load does:
   `applied` through `complete`, or `failed` through `fail` after the coordinator's rollback, so a
   merge replays a cancelled load that ended `applied`. The wait ignores further cancellations and
   runs in an anyio `CancelScope(shield=True)`, because an anyio cancel scope cancels again at
   every await (`infrahub/cancellation.py::finish_despite_cancellation`). When the update raised,
   the caller receives the cancellation instead of the error, so the runner logs
   `The schema load failed after it was cancelled` with the error.
6. The API load (`api/schema.py`) calls the runner through `schema/load_applier.py::SchemaLoadApplier`,
   which runs the runner, then the refresh of the worker's cached branch and schema hash and the send
   of `SchemaUpdatedEvent`, in one task protected the same way, under the schema lock. A request
   cancelled after the load's validation therefore does not stop the load, and a load that ends
   `applied` still refreshes and sends its event before the cancellation is raised. The schema lock
   is held until that work ends, so a send that does not return holds the lock. When the request was
   cancelled and the load or the work after it raised, the applier logs
   `The schema load failed after its request was cancelled` with the error and the branch. The
   runner's own message of step 5 therefore applies only to a load that the runner is called for
   directly, such as the update of the core schema.

A failure of `fail` itself is logged when it is one of `RECORD_WRITE_ERRORS`
(`core/schema_change/record_errors.py`: a `DatabaseError`, a `QueryError`, a `QueryTimeoutError` or
a `neo4j` `Neo4jError`), and the error of the load is raised. When the records were deleted during
the load, for example with the branch, `fail` returns false and the runner logs a warning without a
stack trace, because there is no record left to mark.

When the diff is not empty but the candidate has no operation, the runner calls the coordinator
with `step_id=None`, stores no schema change and logs a warning naming the branch. This
happens when `process()` calculates a value that differs from the stored schema, for example after
an upgrade changed `process()`: the file changed nothing, but the saved schema changes. On a branch
other than the default branch, no merge applies that change, because the merge applies only the
stored operations of the branch. A release that changes `process()` so that it changes a stored schema
therefore needs a graph migration that processes and saves the schema again on every branch.
`tests/unit/core/schema/test_processing_of_a_stored_schema.py` processes the stored internal and core
schema of `processed_internal_and_core_schema.json` again and fails when the result differs; its
message asks for that migration and gives the command that writes the file again.

A rebase passes `step_id=None`, so its migrations use `NoRecordMigrationRecorder`. Each step of a
merge passes its own step ID, so its migrations are recorded under it.

The core schema update of `infrahub upgrade` and `infrahub db update-core-schema`
(`cli/db.py::update_core_schema`) records like a load, but takes no lock, so it must run while no
server or task worker runs, as an upgrade does. Run `infrahub db update-core-schema` with them
stopped too: a schema load during the update could take the same version of the default branch.
It merges the
internal schema, the core models and the deprecated models into one schema file
(`build_core_schema_root`) and builds its candidate with `from_schema_root` and
`enforce_update_support=False`, so a change to a property that has no migration (`UpdateSupport.NOT_SUPPORTED`)
is saved without an error, a migration or a constraint check. The runner applies it with
`DirectMigrations`, so the migrations run in the CLI process with no request context, as the system
user, and stores a schema change on the default branch with the source `core_schema_update`. Any
error of `from_schema_root`, an operation mismatch included, is printed with its traceback on the
migration console, which `infrahub upgrade` shows without `--verbose`, and stops the upgrade with
exit code 1 before any write, as a failed validation does; running it again gives the same error,
because the cause is in the core schema files or in the operation builder, not in the data.
`build_core_schema_candidate` builds the candidate and prints these errors for both the update and
`infrahub upgrade --check`, so the check reports the same error.

`SchemaChangeApplicationRunner.run` takes how the migrations run as one value
(`core/schema/update_coordinator.py`): `WorkflowMigrations`, which holds the request context that
the migration workflow needs, or `DirectMigrations`, which has none. The runner passes its executor
and context to the coordinator, so a workflow run without a context cannot be built. A schema load
passes `WorkflowMigrations`.

A dropdown or enum mutation calls `SchemaChangeRecorder.record_applied` inside its database
transaction, before `update_schema_branch`, because `update_schema_branch` replaces the schema in
the registry of the process before the transaction commits. A failed record write fails the
mutation. Its schema change, its application and its step are created `applied`, with no migration
record. A mutation whose diff is empty stores nothing.

## The order of the migrations

`core/migrations/schema/scheduler.py::MigrationScheduler` orders the migrations of one step, and `core/migrations/schema/runner.py::SchemaMigrationRunner` runs them:

- Each migration class declares its `phase`. The phases run one after another, in the order
  `core/migrations/schema/phases.py::MigrationPhase` defines them: kind updates, node removals,
  attribute and relationship removals, attribute renames, attribute kind changes, attribute
  additions, property updates. Removals run before additions, so a removal and an addition of the
  same attribute name cannot race. An attribute property update (`optional`, `read_only`,
  `unique`) adds or removes the attribute on profile nodes when the change decides whether they
  hold it, and on template nodes when `support_templates` changes in the same load. A uniqueness
  constraints update does the same on profile nodes only. A load that renames an attribute and
  changes its kind, `optional`, `read_only` or `unique` in the same load fails with
  `Unable to find the attribute`, because those migrations look up the new name in the schema before
  the load.
- Kind updates run one at a time, because two duplications of overlapping vertices can each create
  a replacement vertex.
- In the other phases, migrations whose changed kinds overlap, directly or through another
  migration, form a group that runs one migration after another; the groups run at the same time.
  `get_changed_kinds` on the migration class gives the kinds: by default, the kind of the path in
  both schemas (the previous kind found by ID, so a kind renamed in the same load counts), the kinds
  that inherit from it, and their profile and template kinds. A relationship removal adds its peer,
  and a node removal adds the peers of its relationships, because both sides share the Relationship
  vertices.
- The changed kinds leave out two kinds of vertices that groups can write at the same time. Shared
  `AttributeValue` vertices: a migration creates them or moves `HAS_VALUE` edges between them but
  never changes their properties, so two groups that create the same value leave two equal vertices,
  as two concurrent node writes can (nothing enforces one vertex per value). And the vertices of the
  migration's own attribute alone, such as the number pool that an attribute addition creates.
- When a migration reports an error or raises, the other groups of the phase start no new
  migration, the runner waits for the migrations already running, and no later phase runs.

## When each status is set

Schema change, and the application and step of a load:

- `running`: by `start`, at the beginning of a load.
- `applied`: by `complete` at the end of a load, or directly by `record_applied` for a mutation. Only
  this status gets a version and a parent.
- `failed`: by `fail` (`SchemaChangeMarkFailedQuery`) when the update raises, also when the load
  was cancelled during the update. The same statement stores the error on the step and the
  application and closes the migration records of the step.

Migration record:

- `waiting`: when the records are created, before any migration runs.
- `running`: when the task of its migration starts.
- `applied` or `failed`: from the result of its migration; `failed` when the result holds errors.
- When the load fails, `fail` sets an `applied` record to `rolled_back`, because the rollback
  removes what the migration wrote, a `waiting` record to `cancelled`, and a `running` record to
  `failed` with the error of the load added to its errors. A `failed` record keeps its status.

The statuses of a merge application (`running`, `applied`, `refused`, `failed`, `rolled_back`) and of
its steps are in [Schema Changes at Merge](schema-change-merge.md#statuses-of-a-merge-application-and-its-steps).
`staged` of a schema change, `planned` of a migration record, and the statuses of an impact
(`running`, `done`, `failed`) are set by the writes under
[The staged schema change and its impact](#the-staged-schema-change-and-its-impact). The step of an
impact stores the status that `complete_impact` is given, one of the step statuses of an impact
(`passes`, `would_fail`, `conflict`, `not_checked`).

## What can still leave a record `running`

A schema change and its application stay `running` when:

- `fail` raises a record write error after its retries; the runner logs it and raises the error of
  the load;
- the process stops during the load, before `complete` or `fail` runs;
- a core schema update (`cli/db.py::update_core_schema`) is cancelled while `start` creates the
  schema change, so the runner has no recording to mark `failed`. A cancellation of an API load does
  not reach `start`, because the applier shields the whole load.

The coordinator rolls back only on an `Exception`, and `asyncio.CancelledError` is not one. A
cancellation does not reach the coordinator during a load, because the runner shields the update.
A schema update that calls the coordinator without the runner, such as a rebase or a step of a
merge, is not shielded this way.

A migration record keeps an earlier status when one of its own writes fails after the retries, even
when the load succeeds. After a failed load, `fail` closes every record that is `waiting` or
`running`.

## Versions and parents

`SchemaChangeVersionResolver.resolve_next` returns the highest applied version of the branch plus
1, with that schema change as the parent. A branch with no applied schema change starts from the
highest version of the default branch whose `applied_at` is at or before the branch's
`branched_from`, with that schema change as the parent, or from version 1 with no parent.
`applied_at` is the timestamp of the load's writes, not the time it ended, so a branch created while
a load runs its migrations counts that load. The schema lock is held around the resolve and the
write, so two schema changes cannot take the same version.

After a rebase, the next schema change of a branch takes the version after the branch's own last
one, which can equal a version that the default branch applied after the branch was created. No
code renumbers the schema changes of a branch. The copies of a merge take the versions after the
last one of the default branch, and the `upgrade` schema changes of a rebase start from
`resolve_first` ([What a rebase writes](#what-a-rebase-writes)).

## What a rebase writes

`core/schema_change/rebase_updater.py::RebaseSchemaChangeUpdater.update` runs in the transaction of
the rebase, after `Branch.rebase` moves `branched_from`, so the records and `branched_from` change
together. The rebase flow builds the updater inside that transaction, with the schema change
repository, the version resolver and a `StoredSchemaReader` on the transaction, so the updater reads
the rebased schema of the branch and the schema of the default branch at the old `branched_from`
through the same transaction. A failure raises `RebaseSchemaChangeRecordsError`, and the transaction
does not commit.

- A branch whose graph version is `SCHEMA_CHANGE_RECORDS_GRAPH_VERSION` or higher: the operations of
  its applied schema changes that name a kind, an attribute or a relationship that the default branch
  renamed after the old `branched_from` and at or before the rebase get the new name
  (`SchemaOperationNameMover`), with the summary built from them (`move_operation_names`). Only the
  kind, the element name, the value and the previous value of an operation change. Each operation is
  matched by the name that its kind and element had at the old `branched_from`, read through the
  renames of the branch's earlier schema changes, as the merge planner does (`OwnSideNames.around`):
  an element of a kind that the branch renamed is still moved, and a name that the branch gave to
  another element keeps that element.
- A branch with a lower graph version, or none, which was open at the upgrade: its schema changes
  that are not `staged` are deleted with their loads
  (`SchemaChangeDeleteLoadsOfBranchQuery`); the staged schema change of the branch is kept with its
  operations and its impact. Then `replace_with_upgrade_schema_change` stores one or two applied schema
  changes with the source `upgrade`, with no step and no application, built from the difference
  between the schema of the default branch and the rebased schema of the branch
  (`SchemaDifferenceOperationBuilder`). Both schemas are read from the database in the transaction of
  the rebase, the default branch's at the rebase time: the worker's memory can hold a load of the
  default branch that committed after the rebase time, or miss one that committed before it. Of the
  stored schema changes, the first holds the renames, with the removal of each attribute
  or relationship whose name another attribute or relationship of its kind holds in the rebased schema,
  through a rename or through an addition after the removal, the second every other operation. Two
  kinds, attributes or relationships are the same when their IDs match, and are compared by name only
  when one of them has no ID.
  The first takes `resolve_first` as its version and parent, the second the next version with the
  first as its parent; both are created and applied at the rebase time by the system user. An
  attribute that takes the name that another attribute of its kind had, as in a swap or a chain, or a
  kind that takes the name of another kind, by a rename or by an addition after the other kind's
  removal, refuses the rebase before any write of the records, with a
  text that advises making the branch's changes again on a new branch and making each change that
  reuses a name in a separate schema load (`REUSED_NAME_REBASE_ADVICE`): the difference cannot state
  such changes as operations, while a branch that makes each one in a load of its own stores them as
  separate schema changes, which a merge applies in order. The deletion runs without batches, because `IN TRANSACTIONS` needs an
  auto-commit transaction.

## Deleting a branch

`core/branch/data_deleter.py::BranchDataDeleter.delete_branch_data` calls
`SchemaChangeRepository.delete_branch_schema_changes` once, with its batch size. The query
`SchemaChangeDeleteByBranchQuery` deletes, in this order, each part in
`CALL { ... } IN TRANSACTIONS OF $batch_size ROWS`:

1. The applications whose `branch` is the branch and that hold a step of one of its schema changes,
   which are its loads: the migration and validation records of their steps, then each application
   with its steps;
2. The merges whose `source_branch` is the branch and whose status is not `applied`: the records of
   their steps, their validation records, their steps, then the applications;
3. The impacts of the branch: the records of their steps, their steps, then the impacts;
4. The operations of the branch's schema changes, then the schema changes, the staged one included.

An `applied` merge of the branch is kept with its steps, and the
`InfrahubSchemaChangeMergeApplication` query still returns it. A step of it that is linked to a schema
change of the branch, a skipped step, loses that edge and keeps its summary and
`source_schema_change_id`. `DETACH DELETE` removes the edges from the operations to the records with
them. Each batch commits on its own, so the size of a transaction does not depend on the number of
records of one schema change. A deletion that stops part way leaves no record that the next run does
not reach, and running it again deletes the rest. `IN TRANSACTIONS` needs an auto-commit
transaction, which is how the deleter runs its queries.

The query does not follow `SCHEMA_CHANGE_HAS_PARENT`, so a schema change of the default branch that
is the parent of the first schema change of the deleted branch stays. The number that
`delete_branch_data` returns counts only the edges of its other steps.

Other writes delete records:

- The checks of a merge delete the merge applications of the same branch that are not `applied`,
  in batches of `SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE`, before they plan the merge;
- A merge that fails after it wrote its copies, and before `MERGED`, deletes those copies, which are
  schema changes of the default branch, with their operations (`undo_merge_completion`);
- The recovery of a failed merge deletes the copies of that merge in the same way;
- The rebase of a branch open at the upgrade deletes the schema changes of the branch that are not
  `staged`, with their loads ([What a rebase writes](#what-a-rebase-writes));
- Staging a schema change on a branch deletes the one the branch holds, and replacing the staged
  impact of a branch deletes the one before it
  ([The staged schema change and its impact](#the-staged-schema-change-and-its-impact)).

So the applied schema changes of the default branch are deleted only when a merge that wrote them as
copies does not reach `MERGED`.

## Reading the history

`graphql/queries/schema_change.py::InfrahubSchemaChange` reads the branch of the request. It lists
the schema changes by `created_at`, the most recent first, so a `running` or `failed` schema change
sits among the applied ones at the time it was created. Loads, dropdown or enum mutations and the
copies of a merge create and apply their schema changes under the global schema lock, so on one
branch this is also the order of the versions. It pages them with `limit` (default 10, maximum 50)
and `offset`. A `status` filter that is an empty list returns no schema change. A request that
selects `edges` runs the list query and the count query, and a request that selects only `count`
runs the count query alone. The nested fields are paged the same way, with a `count` of all their
records:

- `operations` of a schema change, by position: default 50, maximum 500;
- `steps` of a schema change, its steps inside an application, by the `at` of the application, then
  its `uuid`, then the position of the step: default 10, maximum 50. A merge of several schema
  changes gives each schema change its own step only. The steps of an impact are left out;
- `steps` of an application, by position: default 10, maximum 50;
- a step gives its `application` (null for a step of an impact), its `schema_change` (after a
  merge, the copy for a `branch_on_default` step; none for a skipped step whose branch was deleted)
  and its `left_out_operations` with their reasons. Its `status` is one of the statuses of a step
  of an application (`enums.py::APPLICATION_STEP_STATUSES`), or `PASSES` or `WOULD_FAIL` for the
  step of the impact of a staged schema change (`STAGED_IMPACT_STEP_STATUSES`); the GraphQL
  enumeration does not hold `conflict` and `not_checked`;
- `migrations` of a step, and `validations` of a step or `final_validations` of an application, by
  position: default 50, maximum 500. A page of validation records leaves out their failing nodes.
  `validations` of a step takes `constraint_name`, and then pages and counts only the records of
  that constraint. A planned migration gives its `kind_counts`; a migration that ran gives an empty
  list;
- `failing_nodes` of a validation record: default 10, maximum 100;
- `migrations` of an operation, by the `at` of the application, then its `uuid`, then the position
  of the step, then the position of the migration: default 50, maximum 500. Each edge holds the
  `cause`, `STATED` or `DERIVED`. It reads only the records under a step of an application. A
  migration with no recorded cause is listed under its step only.

A staged schema change also gives its `impact` and its `expected_version`; both are null for every
other schema change, and the resolvers read nothing for them.

- `impact` comes from one loader for all the schema changes of the page
  (`SchemaChangeImpactRepository.get_schema_change_impacts`). It returns the stored fields, and
  `steps` by position (default 10, maximum 50), whose migrations, validations, and failing nodes
  resolve as those of a step of an application.
- `expected_version` is `SchemaChangeVersionResolver.resolve_next` for the branch of the request,
  read with no lock. The branch is read from the database, because the version of a branch with no
  applied schema change depends on its `branched_from`, which a rebase on another worker changes.
- `out_of_date` reads the branch from the database, not from the registry of the worker, and is
  true when its `schema_hash.main` or its `branched_from` differs from the value that the impact
  stores (`models.py::SchemaChangeImpact.is_out_of_date`). It is null for a `running` or
  `failed` impact.
- `data_changes` comes from
  `staging/impact_data_change_reader.py::StagedImpactDataChangeReader`. It reads the kinds of
  `list_impact_record_kinds`, then counts with `StagedDataChangeCounter` the nodes of each kind that
  the impact's branch or the global branch changed after `calculated_at`. A record names a kind as
  the staged schema change leaves it, and the nodes of the branch keep their current label until
  the apply. So a kind that a `node_rename` operation of the staged schema change renames is counted
  under the name before the operation, and its entry shows the new name, as the record does. Every
  kind has an entry, with 0 when none of its nodes changed.
  When the count reached `SCHEMA_CHANGE_STAGED_DATA_CHANGE_SCAN_LIMIT`, `more` is true on every
  entry. A `running` or `failed` impact has no record, so the list is empty and nothing is read.
  These two fields run their queries for one impact: a branch holds one staged schema change, and
  the query returns the schema changes of one branch.

`failing_nodes` gives the stored node IDs with the current kind, display label and detail of each
node that the viewer can view, `total` (which can exceed the number stored), `count` and
`hidden_count`. A node is read on the branch of the application, then on the default branch and,
for a merge, on the merged branch when the default branch does not hold it, because the rollback of
a merge deletes from the default branch the nodes that the merged branch created. A merged branch
that was deleted is not read. The viewer needs the view permission on the kind on the default
branch, on the branch of the application and on the branch that holds the node. So for a merge, a
node that the default branch holds needs the permission on the default branch only, and a node
that only the merged branch holds needs it on the merged branch too. A failing node of a staged
impact is read on the impact's branch only, and the viewer needs the view permission on that branch
(`SchemaChangeImpactNodeValue.failing_node_scope`). Every other stored node, on a
kind that the viewer cannot view or on no branch that is read, is counted in `hidden_count` and
not returned. `FailingNodeViewFilter` (`core/schema_change/failing_node_filter.py`) applies this
rule; the resolver only pages its result. One loader reads the failing nodes of every validation of
a request, keyed by the validation and the branches that it is read on (`FailingNodeKey`): one query
reads the stored nodes of all the validations, and the filter reads each branch once for all of
them, the merged branch of a merge only for the nodes that the default branch does not hold. The
load of a branch and its merge read the same two branches in opposite orders; the branch read first
is then also read for nodes that the other branch holds, and each node is still taken from the first
branch of its own order that holds it.

`InfrahubSchemaChangeMergeApplication(source_branch)` returns the latest merge application of a
branch, whatever its status and the branch of the request. While a branch of that name exists, a
merge from before its creation is left out, because it belongs to an earlier branch of the same name.
A branch that is being deleted counts as no branch.
`MergeApplicationRepository.get_latest_merge_application` applies this rule.

The fields resolve through the loaders of `graphql/loaders/schema_change.py`: one loader for each
field and page of a request, so the records of every parent on the page that asks for the same page
come from one query. The migrations of the operations of every schema change on the page therefore
come from one `SchemaOperationMigrationPageQuery`, which starts from the `uuid` of each schema change.
Each loader opens a read-only session of its own, because graphql-core resolves the nested fields
concurrently. The GraphQL types do not expose `format_version` of a schema change,
`source_schema_change_id` of a step or `nbr_migrations_executed` of a migration record, which the
database holds.

Both queries are in `graphql/schema.py::QUERIES_REQUIRING_AUTHENTICATION`: they need a logged-in
account and no other permission, and are refused to an anonymous user even when anonymous read access
is on. The checker pipeline finds the field among the root selections, including a field selected
through a top-level fragment, and refuses an anonymous request with a 401 before the query runs. The
resolvers also raise `AuthorizationError` for a session that is not authenticated. The error of a
load application and the errors of a migration are the text a load returned to its caller, and the
error of a validation record is the text of the checker; both can hold the text of a database
exception.

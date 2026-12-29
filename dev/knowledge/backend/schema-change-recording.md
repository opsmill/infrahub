# Recording a Schema Change

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-candidates.md](schema-change-candidates.md), [schema-change-merge.md](schema-change-merge.md), [schema-change-apply.md](schema-change-apply.md)

How a schema load stores its schema change while it runs, in which order the migrations of a step
run, when each record gets each status, what can leave a record `running`, in which order the
statements lock the records, and how a schema change gets its version and its parent. The records themselves, the repository, and the reads are in
[Schema Changes](schema-changes.md).

## How a load records its schema change

`api/schema.py::load_schema` runs `SchemaChangeApplicationRunner.run` in place of calling
`SchemaUpdateCoordinator.execute`, inside the schema lock, after the constraint checks pass and only
when the diff is not empty. A load refused before that point stores nothing.

The schema change, its application and its step are required records, so a load whose schema change
cannot be recorded fails and is rolled back. A merge plans its steps from the applied schema changes
of both branches. So does a rebase, which then writes the operations that its steps applied into the
schema changes of the branch ([What a rebase writes](schema-changes.md#what-a-rebase-writes)). The
migration records are created before the migrations run, and a load whose migration records cannot
be created fails and is rolled back, because a recovery reads them to tell whether a migration may
still write. Their later status writes report progress and are best effort.

1. `SchemaChangeRecorder.start` creates the schema change, one application and its one step, all
   `running`, with the operations, at the timestamp the coordinator then uses for every write. The
   records take that timestamp as their `created_at`, so an applied schema change has `created_at`
   equal to `applied_at`, and a load takes it inside the schema lock, so `created_at` keeps the
   order of the versions of the schema changes that loads create. When it fails, the load fails
   before it changes anything. Once it returns, the runner logs a warning for each migration of the
   candidate that has no cause.
2. The coordinator passes the step ID to `core/schema/migration_runner.py::SchemaUpdateMigrationRunner`,
   which runs the migrations of every update that has a step: a load, an apply, and each step of a
   merge, including a step that only migrates. Before it submits the flow, or runs it in the process
   with `DirectMigrations`, the runner sorts the migrations with
   `MigrationScheduler.order`, by phase, then by schema path, then by migration name, because the
   diff gives them in the order of a set; the positions are then the same each time a load runs,
   and the records list in the order the phases run. It creates one `waiting` record for each
   migration, at its position, through the database of the caller, with the edges from the
   operations that caused it, and puts the migrations in `SchemaApplyMigrationData` in the same
   order. The flow sorts them again with the same key, so its positions are those of the records.
   When the records cannot be created, the runner submits nothing and returns the error as the
   exception of the migrations, so the coordinator rolls the update back and the load fails. A flow
   that waits for a task worker therefore has `waiting` records, and the recovery of an apply
   reads its migrations as unfinished.

   The flow `core/migrations/schema/tasks.py::schema_apply_migrations` builds a
   `MigrationRecorder` with `build_migration_recorder`, writing through a database session of its
   own. Its `register` creates no record: it reads the status of the step, and raises
   `SchemaChangeStepNotRunningError` when the step is not `running` or is not stored, before any
   migration writes. An error of that read stops the flow too. The recorder sets a record to
   `running` when its migration starts, and to `applied` or `failed` when that migration ends.
   Each of these statements takes the lock of the step, as the statements that end a step do, and
   writes only while the step is `running`; otherwise it writes nothing and the recorder raises
   `SchemaChangeStepNotRunningError`, which stops the other groups of the phase. So a flow that
   starts after its update was rolled back or recovered writes nothing, and a flow whose step ends
   while it runs starts no further migration and does not overwrite the status that closed its
   records. A status write that fails after its retries is logged, and the migrations go on.
3. `complete` runs as the final step of the coordinator (`SchemaUpdateFinalStep`), after the schema
   is saved and the migrations succeed. It asks `SchemaChangeVersionResolver` for the version and
   the parent and marks the three records `applied`, with `applied_at` equal to the application's
   `at`. When it raises, the coordinator rolls the update back as it does for a failed migration,
   and the load fails. When the schema change, its step, its application or the parent is no longer
   stored, for example because the branch was deleted during the load, `mark_applied` returns false
   and `complete` raises `SchemaChangeRecordNotFoundError` (HTTP 422). The two status writes of the
   repository (`mark_applied` and `mark_failed`) each return whether they changed the records, and
   the recorder or the runner decides what a false result means.
4. When the update raises an `Exception`, the coordinator has already rolled back. The runner calls
   `fail` with the text of the error and raises the same exception again.
5. When the load is cancelled (`asyncio.CancelledError`) after `start` returned, the update runs to
   its end in a task that the runner protects with `asyncio.shield`, and the runner waits for that
   task before it raises the cancellation again. The load then ends as any other load does:
   `applied` through `complete`, or `failed` through `fail` after the coordinator's rollback, so a
   merge replays a cancelled load that ended `applied`. The wait ignores further cancellations and
   runs in an anyio `CancelScope(shield=True)`, because an anyio cancel scope cancels again at every
   await (`infrahub/cancellation.py::finish_despite_cancellation`). When the update raised, the
   caller receives the cancellation instead of the error, so the runner logs `The schema load failed
   after it was cancelled` with the error.
6. The API load (`api/schema.py`) calls the runner through
   `schema/load_applier.py::SchemaLoadApplier`, which runs the runner, then the refresh of the
   worker's cached branch and schema hash and the send of `SchemaUpdatedEvent`, in one task
   protected the same way, under the schema lock. A request cancelled after the load's validation
   therefore does not stop the load, and a load that ends `applied` still refreshes and sends its
   event before the cancellation is raised. The schema lock is held until that work ends, so a send
   that does not return holds the lock. When the request was cancelled and the load or the work
   after it raised, the applier logs `The schema load failed after its request was cancelled` with
   the error and the branch. The runner's own message of step 5 therefore applies only to a load
   that the runner is called for directly, such as the update of the core schema.

A failure of `fail` itself is logged when it is one of `RECORD_WRITE_ERRORS`
(`core/schema_change/record_errors.py`: a `DatabaseError`, a `QueryError`, a `QueryTimeoutError`, a
`neo4j` `Neo4jError` or a `neo4j` `SessionExpired`), and the error of the load is raised. When the
records were deleted during the load, for example with the branch, `fail` returns false and the
runner logs a warning without a stack trace, because there is no record left to mark.

When the diff is not empty but the candidate has no operation, the runner calls the coordinator with
`step_id=None`, stores no schema change and logs a warning naming the branch. This happens when
`process()` calculates a value that differs from the stored schema, for example after an upgrade
changed `process()`: the file changed nothing, but the saved schema changes. On a branch other than
the default branch, no merge applies that change, because the merge applies only the stored
operations of the branch. A release that changes `process()` so that it changes a stored schema
therefore needs a graph migration that processes and saves the schema again on every branch.
`tests/unit/core/schema/test_processing_of_a_stored_schema.py` processes the stored internal and
core schema of `processed_internal_and_core_schema.json` again and fails when the result differs;
its message asks for that migration and gives the command that writes the file again.

Each step of a merge or of a rebase passes its own step ID, so its migrations are recorded under it.
A rebase runs them with the `DIRECT` executor, in the process that runs the rebase ([The rebase lock
and the state of a rebase](branch-status.md#the-rebase-lock-and-the-state-of-a-rebase)).

The core schema update of `infrahub upgrade` and `infrahub db update-core-schema`
(`cli/db.py::update_core_schema`) records like a load, but takes no lock, so it must run while no
server or task worker runs, as an upgrade does. Run `infrahub db update-core-schema` with them
stopped too: a schema load during the update could take the same version of the default branch. It
merges the internal schema, the core models and the deprecated models into one schema file
(`build_core_schema_root`) and builds its candidate with `from_schema_root` and
`enforce_update_support=False`, so a change to a property that has no migration
(`UpdateSupport.NOT_SUPPORTED`) is saved without an error, a migration or a constraint check. The
runner applies it with `DirectMigrations`, so the migrations run in the CLI process with no request
context, as the system user, and stores a schema change on the default branch with the source
`core_schema_update`. Any error of `from_schema_root`, an operation mismatch included, is printed
with its traceback on the migration console, which `infrahub upgrade` shows without `--verbose`, and
stops the upgrade with exit code 1 before any write, as a failed validation does; running it again
gives the same error, because the cause is in the core schema files or in the operation builder, not
in the data. `build_core_schema_candidate` builds the candidate and prints these errors for both the
update and `infrahub upgrade --check`, so the check reports the same error.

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

`core/migrations/schema/scheduler.py::MigrationScheduler` orders the migrations of one step, and
`core/migrations/schema/runner.py::SchemaMigrationRunner` runs them:

- Each migration class declares its `phase`. The phases run one after another, in the order
  `core/migrations/schema/phases.py::MigrationPhase` defines them: kind updates, node removals,
  attribute and relationship removals, attribute renames, attribute kind changes, attribute
  additions, property updates. Removals run before additions, so a removal and an addition of the
  same attribute name cannot race. An attribute property update (`optional`, `read_only`, `unique`)
  adds or removes the attribute on profile nodes when the change decides whether they hold it, and
  on template nodes when `support_templates` changes in the same load. A uniqueness constraints
  update does the same on profile nodes only. A load that renames an attribute and changes its kind,
  `optional`, `read_only` or `unique` in the same load fails with `Unable to find the attribute`,
  because those migrations look up the new name in the schema before the load.
- Kind updates run one at a time, because two duplications of overlapping vertices can each create a
  replacement vertex.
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
- When a migration reports an error or raises, the other groups of the phase start no new migration,
  the runner waits for the migrations already running, and no later phase runs.

## The counts of a planned migration

Count each migration on the nodes it would change at `calculated_at`. A [staged impact](schema-change-staging.md#how-the-impact-is-calculated)
places no restriction on node IDs. For a [pre-merge result](schema-change-merge.md#the-before-merge-result),
`BeforeMergeNodeIdReader` resolves the [merge steps' node scopes](schema-change-merge.md#the-steps)
under the diff lock, once per direction that needs node IDs. `BeforeMergeMigrationCounter` uses
those IDs only for migrations that `MigrationScopeSelector` limits to the scope. The creation
window ends at `calculated_at`. When the merge runs the migrations, `MergeSchemaStepApplier`
sets the end of the window to the merge timestamp and `SchemaMigrationRunner` resolves the IDs
for each step independently.

The counter reads both directions in the merge view. `MigrationMergeView` reads current default and global
data together with the source branch's changes to branch-aware nodes and fields. For example, a
device created on the branch reaches the default branch without its branch-local attributes, so an
attribute addition still counts it. A relationship that the graph merge closes before the migration
runs contributes nothing to the removal count.

`SchemaMigration.count_changes` builds the queries that the migration would run and asks each for
its counts, so the count and the write select the same nodes. For each kind, `kind_counts` holds the
number of nodes the migration would change (`node_count`) and the number of items it would delete
(`deleted_count`): the nodes for a node removal, else their values or peers. A kind that several
queries of the migration select gets the highest node count of them, because they select the same
nodes, and the sum of their deleted counts, because each query deletes other items. A kind with no
node to change has no entry.

The entries are ordered by kind. Each query of the migration returns its entries ordered by kind in
Cypher, `count_changes` sorts the entries it merges from several queries, and
`MigrationImpactCounter` and `PlannedStepMigrationCounter` keep the order of each migration's entries.
`SchemaChangeMigration` raises `ValueError` when its entries are not in strictly increasing order of
kind, so a record with a repeated or unordered kind can be neither built nor read.

The graph has none of the planned writes yet. `MigrationCountDependencyDetector` finds migrations
that select nodes by what an earlier migration writes. It checks earlier phases and earlier
migrations in the same phase in `migration_sort_key` order. `PlannedStepMigrationCounter` also
passes it the history of earlier steps in the same direction.

For these dependencies, `PlannedMigration` holds `None` for `kind_counts` and a
`kind_counts_unknown_reason`. The stored record has empty counts and the reason. GraphQL returns
null with the reason. A known count of zero gives an empty tuple in the plan and an empty list in
GraphQL. `PlannedMigration` rejects both counts with a reason and missing counts without a reason.

| Earlier migration | Later migration not counted | Reason |
| --- | --- | --- |
| Adds or removes an attribute in an earlier step of the same direction | A migration on that attribute of the same kind | `attribute_added_or_removed` |
| Renames a kind (`node.name.update`, `node.namespace.update`) | A migration of a later phase on the renamed kind, which selects by the new name, or on a generic that the kind inherits from before or after the change, which selects its profiles and templates from the kinds that use the generic | `kind_renamed` |
| Renames an attribute (`attribute.name.update`) | A migration of a later phase on the same kind: on that attribute, which selects it by the new name; on the previous name, such as the addition of a new attribute that takes it, whose count reads the graph before the rename; or on the kind as a whole (a schema path of type `node`, such as `node.uniqueness_constraints.update`) | `attribute_renamed` |
| Changes `inherit_from` (`node.inherit_from.update`) | A migration of a later phase on a generic that the kind gains or loses, whose label the nodes gain or lose in the kind update | `inheritance_changed` |
| Removes a kind (`node.remove`) | A migration of a later phase on the removed kind or on a generic that it inherits from, and a relationship removal whose peer is one of them, which would count values that the removal deleted | `kind_removed` |
| Renames a kind or changes its `inherit_from` | Another of these updates of the same kind, which runs after it in the same phase, in the order of `migration_sort_key` | The reason of the earlier migration: `kind_renamed` or `inheritance_changed` |
| Removes a kind (`node.remove`) | The removal of a generic that the kind inherits from or, when the removed kind is a generic, of a kind that uses it, which runs after it in the same phase, in the order of `migration_sort_key`. Both select the nodes of the kind, by its label or the label of its generic, so the later one would count the nodes again | `kind_removed` |

## When each status is set

Schema change, and the application and step of a load:

- `running`: by `start`, at the beginning of a load.
- `applied`: by `complete` at the end of a load, or directly by `record_applied` for a mutation.
  Only this status gets a version and a parent.
- `failed`: by `fail` (`SchemaChangeMarkFailedQuery`) when the update raises, also when the load was
  cancelled during the update. The same statement stores the error on the step and the application
  and closes the migration records of the step.

Migration record:

- `waiting`: when the records are created, before the migrations are submitted.
- `running`: when the task of its migration starts, while the step is `running`.
- `applied` or `failed`: from the result of its migration, while the step is `running`; `failed`
  when the result holds errors.
- When the load fails, `fail` sets an `applied` record to `rolled_back`, because the rollback
  removes what the migration wrote, a `waiting` record to `cancelled`, and a `running` record to
  `failed` with the error of the load added to its errors. A `failed` record keeps its status.

The statuses of an application of type `apply` and of its step are in [Applying a Staged Schema
Change](schema-change-apply.md#the-records-of-an-apply).

The statuses of a merge application (`running`, `applied`, `refused`, `failed`, `rolled_back`) and
of its steps are in [Schema Changes at
Merge](schema-change-merge.md#statuses-of-a-merge-application-and-its-steps). `staged` of a schema
change, `planned` of a migration record, and the statuses of an impact (`running`, `done`, `failed`)
are set by the writes in [Staged Schema
Changes](schema-change-staging.md#the-statements-of-a-staged-schema-change-and-its-impact). The step
of an impact stores `passes` when every validation of the step passed and `would_fail` otherwise;
the impact builder sets it, and `complete_impact` writes it with the step.

## What can still leave a record `running`

A schema change and its application stay `running` when:

- `fail` raises a record write error after its retries; the runner logs it and raises the error of
  the load;
- the process stops during the load, before `complete` or `fail` runs;
- a core schema update (`cli/db.py::update_core_schema`) is cancelled while `start` creates the
  schema change, so the runner has no recording to mark `failed`. A cancellation of an API load does
  not reach `start`, because the applier shields the whole load.

The coordinator rolls back only on an `Exception`, and `asyncio.CancelledError` is not one. A
cancellation does not reach the coordinator during a load, because the runner shields the update. A
schema update that calls the coordinator without the runner, such as a step of a merge, is not
shielded this way.

A migration record keeps an earlier status when one of its own writes fails after the retries, even
when the load succeeds. After a failed load, `fail` closes every record that is `waiting` or
`running`.

The records of a migration flow that no task worker starts stay `waiting` while its update stays
`running`, for example when the worker of an apply stopped after it submitted the flow. They also
stay `waiting` when the flow run is cancelled before it starts, because no code of the flow runs.

## The order of the locks

The statements that update the records of a schema change write them in these orders, which
[Write Lock Order](write-lock-order.md) asks a new statement to follow:

- A statement that writes a step and its migration or validation records writes the step first.
- A statement that writes the application of a load or of an apply and its step writes the schema
  change first, then the application, then the step.
- A statement that updates the application of a merge updates it before its steps and records.
- A statement that writes a staged schema change and its impact writes the schema change first
  ([Staged Schema
  Changes](schema-change-staging.md#the-statements-of-a-staged-schema-change-and-its-impact)).

## Versions and parents

`SchemaChangeVersionResolver.resolve_next` returns the highest applied version of the branch plus 1,
with that schema change as the parent. A branch with no applied schema change starts from the
highest version of the default branch whose `applied_at` is at or before the branch's
`branched_from`, with that schema change as the parent, or from version 1 with no parent.
`applied_at` is the timestamp of the load's writes, not the time it ended, so a branch created while
a load runs its migrations counts that load. The schema lock is held around the resolve and the
write, so two schema changes cannot take the same version.

A rebase with steps gives the applied schema changes of its branch new versions and parents, which
start from `resolve_first`: the version after the last one that the default branch had applied at
the rebase time ([What a rebase writes](schema-changes.md#what-a-rebase-writes)). The schema changes
that the rebase built for a branch open at the upgrade get theirs in the same write. The ones that it
built for the default branch have no version. The next schema change of the branch takes the version
after the branch's own last one, which can equal a version that the default branch applies after the
rebase. The copies of a merge take the versions after the last one of the default branch.

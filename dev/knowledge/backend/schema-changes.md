# Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [schema-change-staging.md](schema-change-staging.md), [schema-change-recording.md](schema-change-recording.md), [database-schema.md](database-schema.md), [query-pattern.md](query-pattern.md), [graphql-execution.md](graphql-execution.md), [async-tasks.md](async-tasks.md), [schema-change-rebase.md](schema-change-rebase.md)

Every schema load and every dropdown or enum mutation that changes the schema of a branch stores a
schema change: the list of operations it made, the time Infrahub applied it to the branch, and the
status of each migration it ran, linked to the operations that caused it. The `InfrahubSchemaChange`
GraphQL query returns them, one branch at a time. The code and its Cypher are in
`backend/infrahub/core/schema_change/`, and the GraphQL types, loaders and resolvers in the
`schema_change.py` modules of `backend/infrahub/graphql/`. How a merge applies the schema changes of
both branches, and what it records, is in [Schema Changes at Merge](schema-change-merge.md), and how
a rebase does it is in [Schema Changes at Rebase](schema-change-rebase.md). How a load, a check and
a mutation build their operations and their schema is in [Schema Change
Candidates](schema-change-candidates.md). How a schema change is staged, how its impact is
calculated, how it is discarded, and the statements that write it are in [Staged Schema
Changes](schema-change-staging.md), and how it is applied is in [Applying a Staged Schema
Change](schema-change-apply.md). How a load records its schema change, the order of the migrations,
the statuses, and the versions are in [Recording a Schema Change](schema-change-recording.md). How
the causes of a migration are calculated is in [Schema Change Causes](schema-change-causes.md); read
it before adding or changing a step of schema processing.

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
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_SCHEMA_CHANGE]->(SchemaChange)
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_VALIDATION]->(SchemaChangeValidation)
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_STEP]->(SchemaChangeStep)
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_SCHEMA_CHANGE]->(SchemaChange)
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_MIGRATION]->(SchemaChangeMigration)
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_VALIDATION]->(SchemaChangeValidation)
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_VALIDATION]->(SchemaChangeValidation)
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_MIGRATION {cause}]->(SchemaChangeMigration)
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_VALIDATION {cause}]->(SchemaChangeValidation)
```

- `SchemaChange`: the branch name as a `branch` property, the status, the source, the version, the
  summary, the operation format version, and `applied_at`. The source is `user` for a schema load or
  a dropdown or enum mutation, `core_schema_update` for the core schema update of an upgrade, and
  `upgrade` for the schema changes that the rebase of a branch open at the upgrade builds; a copy
  that a merge writes takes the source of the schema change it copies. A vertex without the property
  reads as `user`. A schema change that an application owns has no `branch` and no `version` property
  ([Schema changes that an application owns](#schema-changes-that-an-application-owns)). A `staged` schema change is stored and not applied: it has no version, no parent,
  and no `applied_at`. Its steps are the step of each apply of it and at most one step of its
  impact: none while the calculation runs, and none when an operation no longer fits the branch or
  the schema it produces is invalid. Staging replaces the one the branch holds ([Staged Schema
  Changes](schema-change-staging.md#staging)). The name, `<version in five digits>_<summary>`, is
  calculated when the GraphQL resolver reads it, and is the summary alone without a version.
- `SchemaChangeOperation`: one operation, at a `position` from 0. `value` and `previous_value` are
  JSON text, so a `null` value stays apart from a field that is not set. No field holds a vertex ID.
- `SchemaChangeApplication` records a load, a merge, a rebase, or an apply of a staged schema
  change. `application_type` is `load`, `merge`, `rebase` or `apply`. `target_branch` is the branch
  that the application writes: the branch of the schema change for a load or an `apply`, the default
  branch for a merge, and the rebased branch for a rebase. A load's `at` is the timestamp of its
  writes. A merge holds the merge timestamp and the merged branch in `source_branch`. A rebase holds
  the rebase time, the default branch in `source_branch`, and the `branched_from` that the branch
  had before in `branched_from`. Both hold any refusal in `error`, and a refused one can have no
  steps. An `apply` holds the time it started as `at`, and `branch_schema_changed_at` ([the records
  of an apply](schema-change-apply.md#the-records-of-an-apply)).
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
  (`node_count`) and the number of items it would delete (`deleted_count`): the nodes for a node
  removal, else their values or peers. The entries are ordered by kind; `[]` for every other record.
  A `planned` record that is not counted holds `[]` and `kind_counts_unknown_reason`. The model
  raises `ValueError` when a record holds both, or is not `planned` and holds either. [Recording a
  Schema Change](schema-change-recording.md#the-counts-of-a-planned-migration) describes how the
  entries are counted and ordered, and which migrations are not counted.
- `SchemaChangeValidation`: one constraint validated on one schema path, with its result (`passed`,
  `failed` or `error`), the error, `failing_nodes_total`, and at most
  `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` node IDs, each with the detail that the checker
  reported. A validation belongs to a step, a merge application for its final check, a rebase
  application for the data constraints that it validated before its first write and for its final
  check, or a pre-merge impact for its data constraints.
- `SchemaChangeImpact` records what a [staged change](schema-change-staging.md#the-statements-of-a-staged-schema-change-and-its-impact)
  or [merge](schema-change-merge.md#the-before-merge-result) would run. Its `impact_type` is `staged`
  or `before_merge` and its `status` is `running`, `done`, or `failed`.
- `SCHEMA_APPLICATION_HAS_SCHEMA_CHANGE`: from the application of a rebase to a schema change that it
  owns.
- `SCHEMA_OPERATION_CAUSED_MIGRATION` and `SCHEMA_OPERATION_CAUSED_VALIDATION`: from an operation to
  a record of a step of the same schema change, with `cause` set to `stated` or `derived`; at most
  one edge for each pair. A record can have several, and one with none has no recorded cause. The
  final validations and data validations have none. A merge moves the edges of its migration
  records to the operations of its copies. A rebase writes the operations of the branch's schema
  changes in place, so they keep these edges, and an operation that it deletes loses them. No other
  write changes an edge, and the migration records of a failed load keep theirs.

The ID of every record is its `uuid` property, a time-ordered UUID that the repository generates,
and the GraphQL `id` of the record. No query reads a Neo4j element ID.

`SchemaChangeRecordSerializer` (`record_serializer.py`) turns a record into the properties a query
writes, and the properties a query returns back into a record. A field that is `None` is a property
that is not set, so a text property keeps any text, the text `NULL` included. A new field is added
to the dataclass, the serializer and the Cypher that reads or writes it.

## Schema changes that an application owns

The [rebase of a branch that was open at the
upgrade](schema-change-rebase.md#the-rebase-of-a-branch-that-was-open-at-the-upgrade) builds the
schema changes that the default branch and the branch made before the upgrade. The gate stores them
with the application of the rebase, in one statement (`MergeApplicationCreateQuery`), because the
migration records of a step need the operations of its schema change. The application owns them, by the
edge `SCHEMA_APPLICATION_HAS_SCHEMA_CHANGE`.

- An owned schema change is `applied`, has the source `upgrade`, and has no `branch` and no `version`
  property. The reads and the writes that select the schema changes of a branch by `branch` leave it
  out, so the history and the versions of the default branch do not change.
- A read that reaches it through a step returns a branch: the `source_branch` of the application for a
  `default_on_branch` step, and the `target_branch` for a `branch_on_default` step
  (`queries/owned.py::branch_of_schema_change`). The branch of a schema change is never null, in Python
  and in GraphQL.
- The completion of the rebase sets `branch` on the ones built for the rebased branch and deletes their
  edge (`give_built_schema_changes_to_branch`), then gives them a version in the same transaction. A
  refusal or a rollback before that leaves the schema changes of the branch as they were.
- The others are deleted with their application, by the next rebase of the branch or by the deletion of
  the branch: those built for the default branch and, when the rebase was not applied, those built for
  the rebased branch.

## Indexes

The range indexes in `core/graph/index.py` cover the property each query starts from. The server
adds every index in that file each time it starts, so an existing database gets them without a graph
migration.

- `SchemaChange(uuid)` and `SchemaChange(branch)`: the reads and writes of one schema change, and
  those of a branch (versions, history, rebase, deletion, and the staging, the read, the discard,
  and the running applies of its staged schema change). The history read by ID starts from `SchemaChange(uuid)`, with a hint, and keeps the schema changes
  of the branch.
- `SchemaChangeApplication(uuid)`: the writes of an application, and the end of an apply of a staged
  schema change.
- `SchemaChangeApplication(source_branch)`: the reads and deletions of the merges of a branch.
- `SchemaChangeApplication(target_branch)`: the reads and deletions of the rebases of a branch, and
  the deletion of its loads and applies with the branch.
- `SchemaChangeStep(uuid)`: the status writes of a step, and the pages of its records.
- `SchemaChangeValidation(uuid)`: the read of the failing nodes of validation records.
- `SchemaChangeImpact(branch)` for branch deletion and impact replacement.
- `SchemaChangeImpact(uuid)` for reads and updates of one impact and its pages of steps and validations.
- The indexes on `from` of the seven edge types that change a node (`DATA_CHANGE_EDGE_TYPES`), and
  the indexes on `to` of `IS_RELATED`, `HAS_SOURCE` and `HAS_OWNER`:
  `staging/data_change_checker.py::DataChangedQuery`, which tells whether a branch changed a node of
  some kinds after a time ([Data Changes After a Staged
  Impact](schema-change-data-changed.md#the-query-and-its-plan)).

Operations have no index, because every query reaches them through the edge from their schema
change. Migration records have no index either: the pages of a step and of an operation reach them
through the edge from their step or their operation, and read the causes of each record with it.

## Why the edges have no `branch` property

The queries that roll back a write, rebase a branch, calculate a diff and delete the data of a
branch select edges by their `branch` property. An edge without one is invisible to them:

- the rollback of a failed load deletes the schema and data it wrote at its timestamp, and leaves
  the records of that load, which then hold the error;
- the rollback of a merge leaves the copies that the merge wrote on the default branch, so the merge
  and the recovery delete them on their own (`undo_merge_completion`);
- the graph merge and the move of the edges of a rebase neither copy nor change the records; the
  merge writes its copies, and the rebase its changes to the schema changes, through the
  repositories;
- the rollback of a rebase leaves the records, and the rebase changes the schema changes only in the
  transaction that sets its application to `applied`, after which it is not rolled back;
- the branch data deletion loops over `DatabaseEdgeType`, so the edge types of the records are kept
  out of it, in `core/schema_change/enums.py::SchemaChangeEdgeType`.

The branch of a record is the `branch` property of the `SchemaChange` vertex, and the history query
and the branch deletion select by it. A schema change that an application owns has none, and is reached
through its application. An operation and the migration records it caused belong to one
schema change, so the edge between them needs no branch of its own either. An application names the
branch that it writes in `target_branch`, which the deletion of that branch selects by. A merge
application holds the default branch there and the merged branch in `source_branch`, which the
deletion of the merged branch selects by.

## The repository and the reader

`repository.py::SchemaChangeRepository` writes the records of a load, of a staging, of an apply
and of a rebase, discards a staged schema change, reads the versions, the applied and the staged
schema changes and the running applies, and deletes the records of a branch.
Its `Query` classes are in the `queries/` package, one module for each subject:

- `queries/load.py`: the schema change of a load with its operations, its application and its step,
  and their final status;
- `queries/migration.py`: the migration records of a step and their status, and the subquery that
  closes the migration records of a failed step;
- `queries/applied.py`: the reads of the applied schema changes of a branch, the highest version
  included;
- `queries/rebase.py`: the writes of a rebase to the schema changes of its branch: the operations,
  the version and the parent of the ones it keeps, and the deletion of the ones that keep no
  operation;
- `queries/owned.py`: the Cypher that reads the branch of a schema change through its step, and the
  Cypher that deletes the schema changes that applications own;
- `queries/staged.py`: the staging, the read and the discard of the staged schema change of a
  branch, the read that the staged schema view starts from, and the subquery that deletes its impact;
- `queries/impact.py` handles staged impacts for `SchemaChangeImpactRepository`.
- `queries/before_merge.py` handles pre-merge results for `BeforeMergeResultRepository`.
- `queries/staged_apply.py`: the application of an apply of a staged schema change, from its start
  to its end, and the read of the running applies
  ([Applying a Staged Schema Change](schema-change-apply.md));
- `queries/branch_deletion.py`: the deletion of the records of a branch;
- `queries/properties.py`: reads the properties of a record from a column of a result.

`merge_application_repository.py::MergeApplicationRepository` writes and reads the records of a
merge ([Schema Changes at Merge](schema-change-merge.md)), with the `Query` classes of its own
module, as `history_reader.py` and `kind_node_change_repository.py` do. The same class writes and
reads the records of a rebase. Its `ApplicationScope` gives the `application_type` that it creates,
finds by branch and deletes, and the property that names the branch of the user: `source_branch` for
a merge, `target_branch` for a rebase. It also creates the schema changes that an application owns, and
gives those of the rebased branch to that branch.

- `SchemaChangeCreateQuery`: a schema change, its operations, and one application of type `load`
  with one `direct` step, in one statement.
- `SchemaChangeMigrationCreateQuery`: the migration records of a step, and in the same statement one
  `SCHEMA_OPERATION_CAUSED_MIGRATION` edge for each cause of each record, from the operation of the
  step's schema change at the position of the cause; it raises `QueryError` when the step is not
  stored. A cause whose position is not stored creates no edge and leaves the record as it is,
  because the edges are created inside a subquery that returns nothing.
- `SchemaChangeMigrationStatusUpdateQuery`: the status, the result and the errors of the migration
  records of a step at the positions given.
- `SchemaChangeMarkAppliedQuery` and `SchemaChangeMarkFailedQuery`: the final status of a schema
  change, the step of its load and its application, described under [When each status is
  set](schema-change-recording.md#when-each-status-is-set).
- `SchemaChangeAppliedListQuery` (`list_applied_schema_changes`): for each range of a branch and
  applied times, its applied schema changes with their operations, the highest applied version of
  the branch, and the highest version that the branch applied at or before the end of the range, in one
  query. Without an end, the two versions are equal. A merge and a rebase read the schema changes of
  both branches with it.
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
steps of an impact, migration records, and validations of a step, application, or impact),
`SchemaChangeFailingNodeTotalsQuery`, `SchemaChangeFailingNodesQuery`,
`SchemaChangeStepSchemaChangeQuery`, `SchemaChangeImpactRecordKindsQuery`, and
`SchemaOperationMigrationPageQuery`, which `list_operation_migrations` runs for the migration
records that operations caused: those under a step of an application, without a rebase of another
branch, then the planned records under the step of the impact that `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`
links to the schema change of the operation. A record of an impact that is not linked to that schema
change is left out. An operation has no ID of its own in these reads: `SchemaOperationKey` is the ID
of its schema change and its position. `list_validations` takes an optional `constraint_name`: with
it, the page and the count of each step hold only the validation records of that constraint. When
requested, the migration and validation pages include each record's causes, and
`list_operation_migrations` returns them on each link. Each cause holds the operation's position and
the edge's `cause`. The query reads causes after `LIMIT`, in order of operation position. The
serializer rejects causes out of order. Sort the records again after the causes subquery because the
[parallel runtime](cypher-runtimes.md) can reorder the page. `core/schema_change/factory.py` builds
the repositories and the reader.

## What a rebase writes

`RebaseSchemaChangeUpdater.update_from_steps` (`core/schema_change/rebase_updater.py`) runs in the
transaction that sets the application of the rebase to `applied`
(`core/rebase/completion.py::RebaseCompletion`), after [the steps and the final
check](schema-change-rebase.md), so the application and the schema changes of the branch change
together. It does not run for a rebase with no step, which leaves the records as they are. The
updater raises an error that `is_retriable_db_error` accepts, such as a deadlock, as it is, so that
`RebaseCompletion` runs the whole transaction again. Any other failure raises
`RebaseSchemaChangeRecordsError`, the transaction does not commit, and the rebase is rolled back.

1. The branch gets the schema changes that the rebase built for it, which are the ones of its steps
   that have no version ([Schema changes that an application
   owns](#schema-changes-that-an-application-owns)). Only the rebase of a branch that was open at the
   upgrade builds some.
2. `rewrite_applied_schema_changes` writes each applied schema change of the branch, the ones that it
   got included, in the order of the steps:
   - It keeps the operations that its step applied, with the names, the values and the previous values
     of the step. The operations are numbered from 0, and the summary is built from them. An operation
     that the step left out is deleted, for example the addition of a kind that both branches added.
   - It gets a new version and a new parent: the first one follows the last schema change that the
     default branch applied at or before the rebase time (`resolve_first`), and each next one follows
     the one before it.
   - It keeps its ID, its `applied_at`, and its load with the migration records of that load, when it
     has one. This includes a load that a user made on the branch between the upgrade and the rebase.
   - When its step left out all its operations, it is deleted with its load
     (`SchemaChangeDeleteAppliedQuery`). The step of the rebase stays, with its summary and its
     `source_schema_change_id`.

The staged schema change of the branch is not changed.

## Deleting a branch

`core/branch/data_deleter.py::BranchDataDeleter.delete_branch_data` calls
`SchemaChangeRepository.delete_branch_schema_changes` once, with its batch size. The query
`SchemaChangeDeleteByBranchQuery` deletes, in this order, each part in `CALL { ... } IN TRANSACTIONS
OF $batch_size ROWS`:

1. The applications whose `target_branch` is the branch, which are its loads, the `apply`
   applications of its staged schema change and its rebase, and the merges whose `source_branch` is
   the branch and whose status is not `applied`: the migration and validation records of their
   steps, the validation records of the applications, their steps, the schema changes that they own
   with their operations, then the applications.
2. Each impact's step records and data validations, then its steps and the impact itself.
3. The operations of the branch's schema changes, then the schema changes, the staged one included.

An `applied` merge of the branch is kept with its steps, and the
`InfrahubSchemaChangeMergeApplication` query still returns it. A step of it that is linked to a
schema change of the branch, a skipped step, loses that edge and keeps its summary and
`source_schema_change_id`. `DETACH DELETE` removes the edges from the operations to the records with
them. Each batch commits on its own, so the size of a transaction does not depend on the number of
records of one schema change. A deletion that stops part way leaves no record that the next run does
not reach, and running it again deletes the rest. `IN TRANSACTIONS` needs an auto-commit
transaction, which is how the deleter runs its queries.

The query does not follow `SCHEMA_CHANGE_HAS_PARENT`, so a schema change of the default branch that
is the parent of the first schema change of the deleted branch stays. The number that
`delete_branch_data` returns counts only the edges of its other steps.

Other writes delete records:

- The checks of a merge delete the applications of type `merge` whose `source_branch` is the merged
  branch and whose status is not `applied`, in batches of
  `SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE`, before they plan the merge;
- A merge that fails after it wrote its copies, and before `MERGED`, deletes those copies, which are
  schema changes of the default branch, with their operations (`undo_merge_completion`);
- The recovery of a failed merge deletes the copies of that merge in the same way;
- A rebase deletes the application of the earlier rebase of the branch, whatever its status, with
  its steps, its records and the schema changes that it owns, in batches of the same size, before it
  sets `NEED_REBASE`;
- A rebase deletes each operation that its steps left out, and each schema change of the branch that
  keeps none ([What a rebase writes](#what-a-rebase-writes));
- Staging replaces the branch's staged schema change and its impact. Replacing an impact deletes
  the previous impact of that type on the same branch.

So the schema changes in the history of the default branch are deleted only when a merge that wrote
them as copies does not reach `MERGED`.

## Reading the history

`graphql/queries/schema_change.py::InfrahubSchemaChange` reads the branch of the request. It lists
the schema changes by `applied_at`, the most recent first, and a schema change that is not applied
by `created_at`, so a `running`, `failed` or `staged` schema change sits among the applied ones at
the time it was created. Loads, dropdown or enum mutations, the copies of a merge and the apply of a
staged schema change take `applied_at` under the global schema lock, so on one branch this is also
the order of the versions, which `created_at` does not give for an applied staged schema change
([Applying a Staged Schema Change](schema-change-apply.md#the-records-of-an-apply)). The schema
changes that a rebase built for the branch have an `applied_at` before the first stored one, and two
of them have the same one: schema changes with the same time are listed by `uuid`, the last one first.
It pages them with `limit` (default 10, maximum 50)
and `offset`. A `status` filter that is an empty list returns no schema change. An `ids` filter
returns only the schema changes with one of the IDs given: it combines with `status`, a schema
change must match both, and with the pages and the `count`. An ID of a schema change of another
branch returns nothing, and an empty list returns no schema change. With `ids`, the list and count
queries start from the index on the `uuid` of the schema change and not from the one on its
`branch`. The resolver runs the list query only for `edges` and the count query only for `count`.
The nested fields have a `count` of all matching records.

- `operations` of a schema change, by position: default 50, maximum 500;
- `steps` of a schema change, its steps inside an application, by the `at` of the application, then
  its `uuid`, then the position of the step: default 10, maximum 50. A merge of several schema
  changes gives each schema change its own step only. The steps of an impact are left out, and so
  are the steps of a rebase of another branch: a rebase does not change the default branch, so a
  schema change of the default branch does not list the rebases that applied it to a branch;
- `steps` of an application, by position: default 10, maximum 50;
- a step gives its `application` (null for a step of an impact), its `schema_change` (after a merge,
  the copy for a `branch_on_default` step; none for a skipped step whose branch was deleted, or for
  a step of a rebase that left out every operation) and its `left_out_operations` with their
  reasons. The `schema_change` of a step can be one that the application owns: its `branch` is then
  read from the application, and its name has no version. Staged steps return `PASSES` or `WOULD_FAIL`. Pre-merge steps can also return `SKIPPED`,
  `CONFLICT`, or `NOT_CHECKED`.
- `migrations` and `validations` of a step, `data_validations` of an impact, and `final_validations`
  of an application, by position (default 50, maximum 500). The loader reads failing nodes separately.
  `validations` of a step takes `constraint_name`, and then pages and counts only the records of
  that constraint. A planned migration gives its `kind_counts`, or null with
  `kind_counts_unknown_reason` when it is not counted; a migration that ran gives an empty list;
- `failing_nodes` of a validation record: default 10, maximum 100;
- `migrations` of an operation: default 50, maximum 500. The migrations of a rebase of another
  branch are left out. The records under a step of an application come first, by the `at` of the
  application, then its `uuid`, then the position of the step, then the position of the migration.
  The `planned` records of the impact of a staged schema change come after them, by the position of
  the step, then the position of the migration. Each edge holds the `cause`, `STATED` or `DERIVED`.
  A migration with no recorded cause is listed under its step only;
- `causes` of a migration or of a validation record, of an application or of an impact: the
  `position` of each operation that caused it and the `cause`, in the order of the position, and an
  empty list when no cause is recorded. The enumerations are `SchemaChangeMigrationCause` and
  `SchemaChangeValidationCause`. The validation records of the final check of a merge or a rebase, and
  those of the data of a rebase, have none.

A staged schema change also gives its `impact` and its `expected_version`, described in [Staged
Schema Changes](schema-change-staging.md#the-impact-and-the-expected-version-in-graphql).

`failing_nodes` gives the stored node IDs with the current kind, display label and detail of each
node that the viewer can view, `total` (which can exceed the number stored), `count` and
`hidden_count`. A node is read on the `target_branch` of the application, then on the default branch and, for
a merge, on the merged branch when the default branch does not hold it, because the rollback of a
merge deletes from the default branch the nodes that the merged branch created. A merged branch that
was deleted is not read. The viewer needs the view permission on the kind on the default branch, on
the `target_branch` of the application and on the branch that holds the node. So for a merge, a node that the
default branch holds needs the permission on the default branch only, and a node that only the
merged branch holds needs it on the merged branch too. A staged impact only reads and checks access
on its branch. A pre-merge impact reads the source branch first, then the default branch for missing
nodes, and requires view permission on both (`SchemaChangeImpactNodeValue.failing_node_scope`).
`hidden_count` includes stored nodes the viewer cannot see and nodes missing from both branches.
`FailingNodeViewFilter` (`core/schema_change/failing_node_filter.py`) applies this rule; the
resolver only pages its result. One loader reads the failing nodes of every validation of a request,
keyed by the validation and the branches that it is read on (`FailingNodeKey`): one query reads the
stored nodes of all the validations, and the filter reads each branch once for all of them, the
merged branch of a merge only for the nodes that the default branch does not hold. The load of a
branch and its merge read the same two branches in opposite orders; the branch read first is then
also read for nodes that the other branch holds, and each node is still taken from the first branch
of its own order that holds it.

`InfrahubSchemaChangeMergeApplication(source_branch)` returns the latest merge application of a
branch ([Schema Changes at
Merge](schema-change-merge.md#statuses-of-a-merge-application-and-its-steps)).
`InfrahubSchemaChangeRebaseApplication(branch)` returns the latest rebase application of a branch
([Schema Changes at Rebase](schema-change-rebase.md#the-records-of-a-rebase)).

`graphql/loaders/schema_change.py` batches parents by field, page, and selection. `PageSelection`
distinguishes counts alone, records, and records with causes so aliases can request different
views of one page. `SchemaOperationMigrationPageQuery` reads the migrations of the requested
operations and any requested causes in one query. For `failing_nodes { total }` alone,
the loader reads totals in one query without loading node IDs or details. Each loader opens its
own read-only session because graphql-core resolves nested fields concurrently. GraphQL omits
`format_version` of a schema change, `source_schema_change_id` of a step or
`nbr_migrations_executed` of a migration record, which the database holds.

These queries and `InfrahubSchemaChangeBeforeMergeResult` require a logged-in account even with
anonymous read access enabled (`graphql/schema.py::QUERIES_REQUIRING_AUTHENTICATION`). The checker
pipeline finds the field among the root selections, including a field selected through a top-level
fragment, and refuses an anonymous request with a 401 before the query runs. The resolvers also
raise `AuthorizationError` for an unauthenticated session. Load, migration, and validation errors
can contain database exceptions. `BeforeMergeRecordBuilder` omits checker error text from the
validation records of a pre-merge result, and `MergeApplicationRepository` from those of a rebase.

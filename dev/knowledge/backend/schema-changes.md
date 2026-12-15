# Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [schema-change-staging.md](schema-change-staging.md), [database-schema.md](database-schema.md), [query-pattern.md](query-pattern.md), [graphql-execution.md](graphql-execution.md), [async-tasks.md](async-tasks.md)

Every schema load and every dropdown or enum mutation that changes the schema of a branch stores a
schema change: the list of operations it made, the time Infrahub applied it to the branch, and the
status of each migration it ran, linked to the operations that caused it. The `InfrahubSchemaChange`
GraphQL query returns them, one branch at a time. The code and its Cypher are in
`backend/infrahub/core/schema_change/`, and the GraphQL types, loaders and resolvers in the
`schema_change.py` modules of `backend/infrahub/graphql/`. How a merge applies the schema changes of
both branches, and what it records, is in [Schema Changes at Merge](schema-change-merge.md). How a
load, a check and a mutation build their operations and their schema is in [Schema Change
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
  `upgrade` for the schema changes that the rebase of a branch open at the upgrade stores; a copy
  that a merge writes takes the source of the schema change it copies. A vertex without the property
  reads as `user`. A `staged` schema change is stored and not applied: it has no version, no parent,
  and no `applied_at`. Its steps are the step of its impact and the step of each apply of it.
  Staging replaces the one the branch holds ([Staged Schema
  Changes](schema-change-staging.md#staging)). The name, `<version in five digits>_<summary>`, is
  calculated when the GraphQL resolver reads it, and is the summary alone without a version.
- `SchemaChangeOperation`: one operation, at a `position` from 0. `value` and `previous_value` are
  JSON text, so the JSON value `null` stays apart from a field that is not set. No field holds a
  vertex ID.
- `SchemaChangeApplication`: one load or merge that applied schema changes to `branch`, with
  `application_type` (`load`, `merge`, or `apply`, the apply of a staged schema change; `rebase`
  exists and no code writes it), `at`, the error, and for a merge `source_branch`. A load's `at` is
  the timestamp of its writes; a merge's is the merge timestamp and its `branch` is the default
  branch. An `apply` holds the branch of the staged schema change, the timestamp of its writes as
  `at`, and `branch_schema_changed_at`, the `schema_changed_at` of the branch before the apply,
  which is not set when the branch had none, nor on a load or a merge.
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
  for every other record. A `planned` record that is not counted holds `[]` and
  `kind_counts_unknown_reason`. How the entries are counted, and which migrations are not counted,
  is in [Staged Schema Changes](schema-change-staging.md#the-counts-of-a-planned-migration).
- `SchemaChangeValidation`: one constraint validated on one schema path, with its result (`passed`,
  `failed` or `error`), the error, `failing_nodes_total`, and at most
  `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` node IDs, each with the detail that the checker
  reported. The final check of a merge writes them under its application, and the completion of an
  impact under the step of the impact.
- `SchemaChangeImpact`: what schema changes would run on a branch, calculated without applying them,
  with an `impact_type` (`staged`; `before_merge` exists and no code writes it) and a `status`
  (`running`, `done`, or `failed`). Its fields and the writes that set them are in [Staged Schema
  Changes](schema-change-staging.md#the-statements-of-a-staged-schema-change-and-its-impact).
- `SCHEMA_OPERATION_CAUSED_MIGRATION` and `SCHEMA_OPERATION_CAUSED_VALIDATION`: from an operation to
  a record of a step of the same schema change, with `cause` set to `stated` or `derived`; at most
  one edge for each pair. A record can have several, and one with none has no recorded cause. The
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
adds every index in that file each time it starts, so an existing database gets them without a graph
migration.

- `SchemaChange(uuid)` and `SchemaChange(branch)`: the reads and writes of one schema change, and
  those of a branch (versions, history, rebase, deletion, and the staging, the read, the discard,
  and the running applies of its staged schema change). `list_running_staged_applies` for every
  branch starts from no index: it reads every `SchemaChange` vertex and keeps the `staged` ones.
  The history read by ID starts from `SchemaChange(uuid)`, with a hint, and keeps the schema changes
  of the branch.
- `SchemaChangeApplication(uuid)` and `SchemaChangeApplication(source_branch)`: the writes of an
  application, the end of an apply of a staged schema change, and the reads and deletions of the
  merges of a branch.
- `SchemaChangeStep(uuid)`: the status writes of a step, and the pages of its records.
- `SchemaChangeValidation(uuid)`: the read of the failing nodes of validation records.
- `SchemaChangeImpact(branch)`: the deletion of a branch, and the replacement of the staged impact
  of a branch.
- `SchemaChangeImpact(uuid)`: the read, the completion, the failure, and the task ID write of one
  impact, and the pages of its steps.
- The indexes on `from` and on `to` of each edge type of the data graph:
  `staging/data_change_checker.py::DataChangedQuery`, which tells whether a branch changed a node of
  some kinds after a time. They hold the edges of every branch, so the query stops after a number
  of edges read, and then reports that it could not tell when none of them changed such a node.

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
- the graph merge and the graph rebase neither copy nor change the records; the merge writes its
  copies, and the rebase its changes to the stored operations, through the repositories;
- the branch data deletion loops over `DatabaseEdgeType`, so the edge types of the records are kept
  out of it, in `core/schema_change/enums.py::SchemaChangeEdgeType`.

The branch of a record is the `branch` property of the `SchemaChange` vertex, and the history query
and the branch deletion select by it. An operation and the migration records it caused belong to one
schema change, so the edge between them needs no branch of its own either. A merge application holds
the default branch in `branch` and the merged branch in `source_branch`, which the deletion of that
branch selects by.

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
- `queries/rebase.py`: the writes of a rebase, the names in the operations and the `upgrade` schema
  changes that replace the loads of a branch;
- `queries/staged.py`: the staging, the read and the discard of the staged schema change of a
  branch, the read of what the staged schema view is built from, and the subquery that deletes the
  impact of a schema change;
- `queries/staged_apply.py`: the application of an apply of a staged schema change, from its start
  to its end, and the read of the running applies
  ([Applying a Staged Schema Change](schema-change-apply.md));
- `queries/branch_deletion.py`: the deletion of the records of a branch;
- `queries/properties.py`: reads the properties of a record from a column of a result.

`merge_application_repository.py::MergeApplicationRepository` writes and reads the records of a merge
([Schema Changes at Merge](schema-change-merge.md)), with the `Query` classes of its own module, as
`history_reader.py`, `impact_repository.py` and `kind_node_change_repository.py` do.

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
application), `SchemaChangeFailingNodesQuery`, `SchemaChangeStepSchemaChangeQuery`,
`SchemaChangeImpactRecordKindsQuery`, and `SchemaOperationMigrationPageQuery`, which
`list_operation_migrations` runs for the migration records that operations caused: those under a
step of an application, then the planned records under the step of the impact that
`SCHEMA_IMPACT_HAS_SCHEMA_CHANGE` links to the schema change of the operation. A record of an impact
that is not linked to that schema change is left out. An operation has no ID of its own in these
reads: `SchemaOperationKey` is the ID of its schema change and its position. `list_impact_steps`
returns a page of the steps of each impact with their count; an impact without a step has a count of
0, and an impact that is not stored has no key. `list_validations` takes an optional
`constraint_name`: with it, the page and the count of each step hold only the validation records of
that constraint. `list_impact_record_kinds` returns, for each impact, the kinds that the migration
and validation records of its steps name (`schema_kind`), in alphabetical order; an impact without a
record has no kind. The pages of migration and validation records (`list_migrations`,
`list_validations`, `list_parent_validations`) return each record with its causes
(`CausedMigration`, `CausedValidation`), and `list_operation_migrations` returns them on each link:
the causes are `SchemaItemCause` (`core/models.py`), the position of each operation with an edge to
the record and the `cause` of the edge, in the order of the position. A record with no edge has no
cause. The query of the page reads the causes after its `LIMIT`, so it reads those of the records of
the page only.
`core/schema_change/factory.py` builds the repositories and the reader.

## What a rebase writes

`core/schema_change/rebase_updater.py::RebaseSchemaChangeUpdater.update` runs in the transaction of
the rebase, after `Branch.rebase` moves `branched_from`, so the records and `branched_from` change
together. The rebase flow builds the updater inside that transaction, with the schema change
repository, the version resolver and a `StoredSchemaReader` on the transaction, so the updater reads
the rebased schema of the branch and the schema of the default branch at the old `branched_from`
through the same transaction. A failure raises `RebaseSchemaChangeRecordsError`, and the transaction
does not commit.

- A branch whose graph version is `SCHEMA_CHANGE_RECORDS_GRAPH_VERSION` or higher: the operations of
  its applied schema changes that name a kind, an attribute or a relationship that the default
  branch renamed after the old `branched_from` and at or before the rebase get the new name
  (`SchemaOperationNameMover`), with the summary built from them (`move_operation_names`). Only the
  kind, the element name, the value and the previous value of an operation change. Each operation is
  matched by the name that its kind and element had at the old `branched_from`, read through the
  renames of the branch's earlier schema changes, as the merge planner does (`OwnSideNames.around`):
  an element of a kind that the branch renamed is still moved, and a name that the branch gave to
  another element keeps that element.
- A branch with a lower graph version, or none, which was open at the upgrade: its schema changes
  that are not `staged` are deleted with their loads (`SchemaChangeDeleteLoadsOfBranchQuery`); the
  staged schema change of the branch is kept with its operations and its impact. Then
  `replace_with_upgrade_schema_change` stores one or two applied schema changes with the source
  `upgrade`, with no step and no application, built from the difference between the schema of the
  default branch and the rebased schema of the branch (`SchemaDifferenceOperationBuilder`). Both
  schemas are read from the database in the transaction of the rebase, the default branch's at the
  rebase time: the worker's memory can hold a load of the default branch that committed after the
  rebase time, or miss one that committed before it. Of the stored schema changes, the first holds
  the renames, with the removal of each attribute or relationship whose name another attribute or
  relationship of its kind holds in the rebased schema, through a rename or through an addition
  after the removal, the second every other operation. Two kinds, attributes or relationships are
  the same when their IDs match, and are compared by name only when one of them has no ID. The first
  takes `resolve_first` as its version and parent, the second the next version with the first as its
  parent; both are created and applied at the rebase time by the system user. An attribute that
  takes the name that another attribute of its kind had, as in a swap or a chain, or a kind that
  takes the name of another kind, by a rename or by an addition after the other kind's removal,
  refuses the rebase before any write of the records, with a text that advises making the branch's
  changes again on a new branch and making each change that reuses a name in a separate schema load
  (`REUSED_NAME_REBASE_ADVICE`): the difference cannot state such changes as operations, while a
  branch that makes each one in a load of its own stores them as separate schema changes, which a
  merge applies in order. The deletion runs without batches, because `IN TRANSACTIONS` needs an
  auto-commit transaction.

## Deleting a branch

`core/branch/data_deleter.py::BranchDataDeleter.delete_branch_data` calls
`SchemaChangeRepository.delete_branch_schema_changes` once, with its batch size. The query
`SchemaChangeDeleteByBranchQuery` deletes, in this order, each part in `CALL { ... } IN TRANSACTIONS
OF $batch_size ROWS`:

1. The applications whose `branch` is the branch and that hold a step of one of its schema changes,
   which are its loads: the migration and validation records of their steps, then each application
   with its steps;
2. The merges whose `source_branch` is the branch and whose status is not `applied`: the records of
   their steps, their validation records, their steps, then the applications;
3. The impacts of the branch: the records of their steps, their steps, then the impacts;
4. The operations of the branch's schema changes, then the schema changes, the staged one included.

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

- The checks of a merge delete the merge applications of the same branch that are not `applied`, in
  batches of `SCHEMA_CHANGE_UNAPPLIED_MERGE_DELETE_BATCH_SIZE`, before they plan the merge;
- A merge that fails after it wrote its copies, and before `MERGED`, deletes those copies, which are
  schema changes of the default branch, with their operations (`undo_merge_completion`);
- The recovery of a failed merge deletes the copies of that merge in the same way;
- The rebase of a branch open at the upgrade deletes the schema changes of the branch that are not
  `staged`, with their loads ([What a rebase writes](#what-a-rebase-writes));
- Staging a schema change on a branch deletes the one the branch holds, and replacing the staged
  impact of a branch deletes the one before it ([Staged Schema
  Changes](schema-change-staging.md#the-statements-of-a-staged-schema-change-and-its-impact)).

So the applied schema changes of the default branch are deleted only when a merge that wrote them as
copies does not reach `MERGED`.

## Reading the history

`graphql/queries/schema_change.py::InfrahubSchemaChange` reads the branch of the request. It lists
the schema changes by `applied_at`, the most recent first, and a schema change that is not applied
by `created_at`, so a `running`, `failed` or `staged` schema change sits among the applied ones at
the time it was created. Loads, dropdown or enum mutations, the copies of a merge and the apply of a
staged schema change take `applied_at` under the global schema lock, so on one branch this is also
the order of the versions. A staged schema change keeps the `created_at` of its staging when it is
applied, so `created_at` does not give that order: a load forced between the staging and the apply
has a lower version and a later `created_at`. It pages them with `limit` (default 10, maximum 50)
and `offset`. A `status` filter that is an empty list returns no schema change. An `ids` filter
returns only the schema changes with one of the IDs given: it combines with `status`, a schema
change must match both, and with the pages and the `count`. An ID of a schema change of another
branch returns nothing, and an empty list returns no schema change. With `ids`, the list and count
queries start from the index on the `uuid` of the schema change and not from the one on its
`branch`. A request that selects `edges` runs the list query and the count query, and a request that
selects only `count` runs the count query alone. The nested fields are paged the same way, with a
`count` of all their records:

- `operations` of a schema change, by position: default 50, maximum 500;
- `steps` of a schema change, its steps inside an application, by the `at` of the application, then
  its `uuid`, then the position of the step: default 10, maximum 50. A merge of several schema
  changes gives each schema change its own step only. The steps of an impact are left out;
- `steps` of an application, by position: default 10, maximum 50;
- a step gives its `application` (null for a step of an impact), its `schema_change` (after a merge,
  the copy for a `branch_on_default` step; none for a skipped step whose branch was deleted) and its
  `left_out_operations` with their reasons. Its `status` is one of the statuses of a step of an
  application (`enums.py::APPLICATION_STEP_STATUSES`), or `PASSES` or `WOULD_FAIL` for the step of
  the impact of a staged schema change (`STAGED_IMPACT_STEP_STATUSES`); the GraphQL enumeration does
  not hold `conflict` and `not_checked`;
- `migrations` of a step, and `validations` of a step or `final_validations` of an application, by
  position: default 50, maximum 500. A page of validation records leaves out their failing nodes.
  `validations` of a step takes `constraint_name`, and then pages and counts only the records of
  that constraint. A planned migration gives its `kind_counts`, or null with
  `kind_counts_unknown_reason` when it is not counted; a migration that ran gives an empty list;
- `failing_nodes` of a validation record: default 10, maximum 100;
- `migrations` of an operation: default 50, maximum 500. The records under a step of an application
  come first, by the `at` of the application, then its `uuid`, then the position of the step, then
  the position of the migration. The `planned` records of the impact of a staged schema change come
  after them, by the position of the step, then the position of the migration. Each edge holds the
  `cause`, `STATED` or `DERIVED`. A migration with no recorded cause is listed under its step only;
- `causes` of a migration or of a validation record, of an application or of an impact: the
  `position` of each operation that caused it and the `cause`, in the order of the position, and an
  empty list when no cause is recorded. The enumerations are `SchemaChangeMigrationCause` and
  `SchemaChangeValidationCause`. The validation records of the final check of a merge have none.

A staged schema change also gives its `impact` and its `expected_version`; both are null for every
other schema change, and the resolvers read nothing for them.

- `impact` comes from one loader for all the schema changes of the page
  (`SchemaChangeImpactRepository.get_schema_change_impacts`). It returns the stored fields, and
  `steps` by position (default 10, maximum 50), whose migrations, validations, and failing nodes
  resolve as those of a step of an application.
- `expected_version` is `SchemaChangeVersionResolver.resolve_next` for the branch of the request,
  read with no lock. The branch is read from the database, because the version of a branch with no
  applied schema change depends on its `branched_from`, which a rebase on another worker changes.
- `out_of_date` and `data_changed` are calculated at each read, from the branch as it is then
  ([Staged Schema Changes](schema-change-staging.md#fields-calculated-when-the-impact-is-read)).

`failing_nodes` gives the stored node IDs with the current kind, display label and detail of each
node that the viewer can view, `total` (which can exceed the number stored), `count` and
`hidden_count`. A node is read on the branch of the application, then on the default branch and, for
a merge, on the merged branch when the default branch does not hold it, because the rollback of a
merge deletes from the default branch the nodes that the merged branch created. A merged branch that
was deleted is not read. The viewer needs the view permission on the kind on the default branch, on
the branch of the application and on the branch that holds the node. So for a merge, a node that the
default branch holds needs the permission on the default branch only, and a node that only the
merged branch holds needs it on the merged branch too. A failing node of a staged impact is read on
the impact's branch only, and the viewer needs the view permission on that branch
(`SchemaChangeImpactNodeValue.failing_node_scope`). Every other stored node, on a kind that the
viewer cannot view or on no branch that is read, is counted in `hidden_count` and not returned.
`FailingNodeViewFilter` (`core/schema_change/failing_node_filter.py`) applies this rule; the
resolver only pages its result. One loader reads the failing nodes of every validation of a request,
keyed by the validation and the branches that it is read on (`FailingNodeKey`): one query reads the
stored nodes of all the validations, and the filter reads each branch once for all of them, the
merged branch of a merge only for the nodes that the default branch does not hold. The load of a
branch and its merge read the same two branches in opposite orders; the branch read first is then
also read for nodes that the other branch holds, and each node is still taken from the first branch
of its own order that holds it.

`InfrahubSchemaChangeMergeApplication(source_branch)` returns the latest merge application of a
branch, whatever its status and the branch of the request. While a branch of that name exists, a
merge from before its creation is left out, because it belongs to an earlier branch of the same
name. A branch that is being deleted counts as no branch.
`MergeApplicationRepository.get_latest_merge_application` applies this rule.

The fields resolve through the loaders of `graphql/loaders/schema_change.py`: one loader for each
field and page of a request, so the records of every parent on the page that asks for the same page
come from one query. The migrations of the operations of every schema change on the page therefore
come from one `SchemaOperationMigrationPageQuery`, which starts from the `uuid` of each schema
change. The `causes` of a migration or validation record come with the page that returns the record,
so a request that selects them runs no other query. Each loader opens a read-only session of its
own, because graphql-core resolves the nested fields concurrently. The GraphQL types do not expose
`format_version` of a schema change,
`source_schema_change_id` of a step or `nbr_migrations_executed` of a migration record, which the
database holds.

Both queries are in `graphql/schema.py::QUERIES_REQUIRING_AUTHENTICATION`: they need a logged-in
account and no other permission, and are refused to an anonymous user even when anonymous read
access is on. The checker pipeline finds the field among the root selections, including a field
selected through a top-level fragment, and refuses an anonymous request with a 401 before the query
runs. The resolvers also raise `AuthorizationError` for a session that is not authenticated. The
error of a load application and the errors of a migration are the text a load returned to its
caller, and the error of a validation record is the text of the checker; both can hold the text of a
database exception.

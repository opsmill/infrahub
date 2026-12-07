# Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [database-schema.md](database-schema.md), [query-pattern.md](query-pattern.md), [graphql-execution.md](graphql-execution.md), [async-tasks.md](async-tasks.md)

Every schema load and every dropdown or enum mutation that changes the schema of a branch stores a
schema change: the list of operations it made, the time Infrahub applied it to the branch, and the
status of each migration it ran, linked to the operations that caused it. The `InfrahubSchemaChange`
GraphQL query returns them, one branch at a time. The code and its Cypher are in
`backend/infrahub/core/schema_change/`, and the GraphQL types, loaders and resolvers in the
`schema_change.py` modules of `backend/infrahub/graphql/`. How the causes of a migration are
calculated is in [Schema Change Causes](schema-change-causes.md); read it before adding or changing a
step of schema processing.

## The records and their edges

The four records are frozen dataclasses (`core/schema_change/models.py`). They are not schema nodes
and not `StandardNode` vertices: the generic node API does not read them, a branch does not version
them, and no record has an edge to `Root`, because every query reaches a record through its schema
change or its application.

```text
(SchemaChange)-[:SCHEMA_CHANGE_HAS_OPERATION]->(SchemaChangeOperation)
(SchemaChange)-[:SCHEMA_CHANGE_HAS_APPLICATION]->(SchemaChangeApplication)
(SchemaChange)-[:SCHEMA_CHANGE_HAS_PARENT]->(SchemaChange)
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_MIGRATION]->(SchemaChangeMigration)
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_MIGRATION {cause}]->(SchemaChangeMigration)
```

- `SchemaChange`: the branch name as a `branch` property, the status, the source, the version, the
  summary, the operation format version, and `applied_at`. The source is `user` for a schema load
  or a dropdown or enum mutation, and `core_schema_update` for the core schema update of an upgrade;
  a vertex without the property reads as `user`. The name, `<version in five digits>_<summary>`,
  is calculated when the GraphQL resolver reads it, and is the summary alone without a version.
- `SchemaChangeOperation`: one operation, at a `position` from 0. `value` and `previous_value` are
  JSON text, so the JSON value `null` stays apart from a field that is not set. No field holds a
  vertex ID.
- `SchemaChangeApplication`: one time the schema change was applied to a branch, with `at`, the
  timestamp of every graph write of the load, and `error` when it failed.
- `SchemaChangeMigration`: one migration of the application, identified by its `position` in the
  list of migrations, because two migrations of one load can have the same name and schema path.
  The schema path is stored as its parts, without the schema ID.
- `SCHEMA_OPERATION_CAUSED_MIGRATION`: from an operation to a migration record of the same schema
  change, with `cause` set to `stated` or `derived`; at most one edge for each pair. A migration
  record can have several, and one with none is a migration with no recorded cause. The edge is
  never changed, and the migration records of a failed load keep theirs.

The ID of every record is its `uuid` property, a time-ordered UUID that the repository generates,
and the GraphQL `id` of the record. No query reads a Neo4j element ID.

`SchemaChangeRecordSerializer` (`record_serializer.py`) turns a record into the properties a query
writes, and the properties a query returns back into a record. A field that is `None` is a property
that is not set, so a text property keeps any text, the text `NULL` included. A new field is added
to the dataclass, the serializer and the Cypher that reads or writes it.

## Indexes

Three range indexes in `core/graph/index.py` cover the property each query starts from. The server
adds every index in that file each time it starts, so an existing database gets them without a
graph migration.

- `SchemaChange(uuid)`: marking a schema change applied or failed, finding the parent, the pages of
  operations and applications, and the pages of the migration records that operations caused.
- `SchemaChange(branch)`: the highest version of a branch, the list and the count of the history
  query, and the branch deletion. The records of the default branch are never deleted, so their
  number only grows.
- `SchemaChangeApplication(uuid)`: creating the migration records, setting their status, and the
  pages of migration records.

Operations and migration records have no index, because every query reaches them through the edge
from their schema change or application.

## Why the edges have no `branch` property

The queries that roll back a write, rebase a branch, calculate a diff and delete the data of a
branch select edges by their `branch` property. An edge without one is invisible to them:

- the rollback of a failed load deletes the schema and data it wrote at its timestamp, and leaves
  the records of that load, which then hold the error;
- a merge and a rebase neither copy nor change the records of either branch;
- the branch data deletion loops over `DatabaseEdgeType`, so the edge types of the records are kept
  out of it, in `core/schema_change/enums.py::SchemaChangeEdgeType`.

The branch of a record is the `branch` property of the `SchemaChange` vertex, and the history query
and the branch deletion select by it. An operation and the migration records it caused belong to one
schema change, so the edge between them needs no branch of its own either.

## The repository and the reader

`repository.py::SchemaChangeRepository` writes the records, reads the versions and deletes the
records of a branch, with the `Query` classes of the same module:

- `SchemaChangeCreateQuery`: a schema change, its operations and one application, in one statement.
- `SchemaChangeMigrationCreateQuery`: the migration records of an application, and in the same
  statement one `SCHEMA_OPERATION_CAUSED_MIGRATION` edge for each cause of each record, from the
  operation of the schema change at the position of the cause; it raises `QueryError` when the
  application is not stored. A cause whose position is not stored creates no edge and leaves the
  record as it is, because the edges are created inside a subquery that returns nothing.
- `SchemaChangeMigrationStatusUpdateQuery`: the status, the result and the errors of the migration
  records at the positions given.
- `SchemaChangeMarkAppliedQuery` and `SchemaChangeMarkFailedQuery`: the final status of a schema
  change and its application, described under [When each status is set](#when-each-status-is-set).
- `SchemaChangeHighestVersionQuery` and `SchemaChangeHighestVersionAtQuery`: the applied schema
  change with the highest version of a branch, the second one among those whose `applied_at` is at
  or before a time.
- `SchemaChangeDeleteByBranchQuery`: described under [Deleting a branch](#deleting-a-branch).

Each write is one statement. Outside a transaction, a write that Neo4j rejects with a transient
error runs again, with the retry settings of the database. Inside a transaction it does not run
again, because a failed statement aborts the transaction and only its owner can run it again.

`history_reader.py::SchemaChangeHistoryReader` holds the paged reads of the history query, with
`SchemaChangeListQuery`, `SchemaChangeCountQuery`, the three subclasses of `RecordPageQuery`
(`SchemaChangeOperationPageQuery`, `SchemaChangeApplicationPageQuery`,
`SchemaChangeMigrationPageQuery`), and `SchemaOperationMigrationPageQuery`, which
`list_operation_migrations` runs for the migration records that operations caused. An operation has
no ID of its own in these reads: `SchemaOperationKey` is the ID of its schema change and its
position. `core/schema_change/factory.py` builds both.

## How a load, a check and a mutation build their schema

All three build a `SchemaCandidate` (operations, processed schema, `SchemaUpdateValidationResult`)
with `SchemaCandidateBuilder`, which `factory.py::build_schema_candidate_builder` builds. The
candidate schema is the schema that `SchemaChangeApplier` builds from the operations, except when a
schema file changes nothing (see step 3 below).

A schema load and a schema check call `api/schema.py::build_candidate_from_submitted_schemas`.
It first passes the files through `SubmittedSchemaIdResolver`, which keeps only the IDs that the
branch holds for the same element, removes or skips the others with a warning, or refuses the load
(see *IDs in a submitted schema* in `schema-definitions.md`). It then calls `from_schema_root`
through `api/schema.py::build_candidate_from_schemas`:

1. When the file gives a kind of the branch schema an ID that the branch schema does not hold, it
   raises `SchemaNotFoundError` before any operation is built. Laying that file over the branch
   schema would replace the kind whole, which no operation states. A load or a check does not
   reach this error, because the resolver has already removed or refused such an ID; it guards the
   other callers of `from_schema_root`.
2. When the file renames a kind and states a kind without an ID under the old name of that kind,
   it raises `SchemaNameReusedError` (HTTP 422) before any operation is built. Laying the file over
   the branch schema (`SchemaBranch.load_schema`) and saving the schema
   (`SchemaManager.update_schema_to_db`, which saves generics before nodes and, within each, added
   kinds before changed kinds) both find a kind without an ID by its name. Depending on the order
   of the two kinds in the file, the new kind is merged into the renamed kind and lost, or it
   overwrites the stored row of the renamed kind.
3. `SchemaOperationBuilder` lays the merged file over a copy of the branch schema, processes it,
   diffs it against the branch schema, and keeps each path of that diff that the file states as an
   operation. A file states the fields its model has as set, so `SchemaRoot.merge` and
   `SchemaRoot.duplicate`, which the check of submitted IDs uses, dump the files with `exclude_unset`:
   a field that no file states stays unset and gives no operation.
   That processed copy is the direct-load schema. When its diff is empty, the file gives no operation,
   and `from_schema_root` returns the direct-load schema as the candidate without steps 4 to 6:
   applying no operation would rebuild the branch schema, which the direct-load schema equals. A
   core schema update with no change to the core schema, and a load of an unchanged file, therefore
   process the schema once. A renamed kind gives one
   `node_rename` operation that sets its name and namespace together, so the kind never passes
   through a kind between the two. The operations of removed kinds come first, then those of
   changed kinds, then the `node_add` operations. Within a kind, the renames of attributes and
   relationships come before the additions, so an added relationship can take a name that a rename
   frees. A changed element is matched to the file's element by ID first, because before
   processing a node can hold an element inherited from a generic beside its own element of the
   same name.
4. When the operations free an attribute name of a kind, or a kind, and give it to another owner
   in the same load, the builder raises `SchemaNameReusedError` (HTTP 422) before any operation is
   applied. A name is freed by a rename or a removal, and taken by a rename or an add. An attribute
   name that a generic frees or takes counts for every kind that inherits from the generic
   (`used_by`), because the data migration of the generic's attribute changes the nodes of those
   kinds. The data migrations of attribute renames, adds and removals find attributes by name, and
   those of kind renames find nodes by the label of the kind. The phases run removals, then renames,
   then additions (see [The order of the migrations](#the-order-of-the-migrations)), but all the
   renames of a load run in one phase, so a chain or a swap of names in one load can reach the wrong
   attribute or node. The refusal also covers a name that a removal or a rename frees and an
   addition takes, although the phase order would apply such a load correctly. The message tells
   the user to load the changes in separate steps. Relationship names are not refused, and neither
   is a name that moves between an attribute and a relationship: the data of a relationship is
   keyed by its identifier, which a load cannot change (`UpdateSupport.NOT_SUPPORTED`), and a
   relationship rename has no data migration. Chained and swapped relationship renames therefore
   load.
5. The applier applies the operations to a copy of the branch schema and processes it. An element
   operation names its element by its name before the load. While a chain or a swap of renames
   runs, two elements of a kind can share a name; the applier then picks the element that no
   earlier operation renamed, tracking renamed elements by ID. After the last operation, a rename
   that leaves two elements of a kind with the same name raises
   `SchemaOperationTargetExistsError`. `FieldNameChanges` then rewrites the path properties of
   each kind (`SCHEMA_PATH_PROPERTIES`: `uniqueness_constraints`, `human_friendly_id`,
   `display_labels`, `order_by` and `default_filter`) to the names after the load, except the ones
   that a `node_property` operation set. A value that an operation set already uses the names
   after the load, as the direct load keeps a value that the file states over the rewritten one.
   So the builder makes a `node_property` operation for each path property that the file states,
   unless the branch value, both as it is and rewritten, equals the file's value.
6. `SchemaCandidateComparer` compares the applied schema with the direct-load schema, kind by kind,
   without the IDs of the kinds and of their attributes and relationships: saving a schema gives a
   new kind or element a database ID whatever ID the file set, and the operations hold no ID.

`SchemaBranch.diff` skips a kind that both schemas store under the same hash, so the diff of step 3
and the diff that the validation of the candidate reads trust the hash stored for each kind. Code that changes a kind therefore
changes a copy (`SchemaBranch.get(..., duplicate=True)`) and stores it with `SchemaBranch.set`. A node
read with `duplicate=False` and changed in place keeps the hash it was stored under, so the diff, and
with it the operations, the migrations and the save of a load, miss that change.

`SchemaBranch.process_inheritance` also trusts the stored hashes. At the end of each run it records,
for each node that inherits, the hash of the node and the hashes of its generics, and
`SchemaBranch.duplicate` and `SchemaBranch.duplicate_with_own_cache` carry the record to the copy. A
later run skips the copy, the inheritance and the store of a node while all these hashes are
unchanged. It still validates the node against each generic and, unless the namespace of the node is
`Internal`, lists it in the `used_by` of its generics, as it does for a node it does not skip. A
generic changed in place keeps its hash, so the nodes that inherit from it miss that change too.

The hash of a kind leaves out `source_attribute_id`, the ID of the generic's attribute that an
inherited attribute comes from. `NodeInheritanceHandler` finds a renamed attribute of a generic
through that ID only, and a generic's attribute has no ID until it is saved, so a candidate built
before the save holds inherited attributes without it. Two places set it afterwards:

- `SchemaManager.update_schema_to_db` saves generics before nodes, and sets the ID on a copy of each
  node before it saves the node.
- `SchemaBranch.set` keeps the copy already cached under a hash. When the copy it is given holds a
  `source_attribute_id` that the cached copy lacks, it replaces the cached copy with a duplicate of
  it that has that ID. It does not change a `source_attribute_id` that the cached copy already holds.

When the applier refuses an operation, raises a `ValueError` (a malformed operation, or an applied
schema that processing refuses), or a kind differs, the builder raises
`SchemaOperationsRebuildError` (HTTP 422), whose message says that the error is in Infrahub, not in
the file, and names the kinds. It is not a 5XX, because the SDK retries those and the same file always
gives the same result. For a `ValueError` it names every kind that the operations name. The
operation builder already processed the same file without an error, so such a `ValueError` comes
from the operations, and it does not reach the API as `SchemaNotValidError` (HTTP 422). The load saves nothing, and the check returns the same error. A load
that changes the schema therefore processes it twice. A file that gives a new kind, or a new attribute or
relationship of an existing kind, an ID loads as if it gave none.

A dropdown or enum mutation (`graphql/mutations/schema.py::apply_attribute_property_change`) reads
the list of the attribute, validates the change and builds the new list inside the schema lock. It
builds one `element_property` operation on `choices` or `enum` that sets the whole list, with the
list it read as the previous value, and calls `from_operations`, which applies it without a
comparison.

The applier raises `SchemaOperationTargetNotFoundError` for an operation whose kind, attribute or
relationship the schema does not have, and `SchemaOperationTargetExistsError` (HTTP 422) for an add
whose kind, attribute or relationship the schema already has.

### Every load checks its operations

Because every load and check of a file that changes the schema compares the applied schema with the
direct-load schema, every test that loads a schema fails when the operations miss a change of the
file. No setting or test fixture
turns the comparison off, and a server or task worker in a container compares the same way.

## How a load records its schema change

`api/schema.py::load_schema` runs `SchemaChangeApplicationRunner.run` in place of calling
`SchemaUpdateCoordinator.execute`, inside the schema lock, after the constraint checks pass and only
when the diff is not empty. A load refused before that point stores nothing.

The schema change and its application are required records, so a load whose schema change cannot
be recorded fails and is rolled back. They are kept for merge and rebase to read in later work;
today neither reads them, and both apply their migrations with `application_id=None`, which records
no migration. The migration records report
progress and are best effort.

1. `SchemaChangeRecorder.start` creates the schema change and one application, both `running`, with
   the operations, at the timestamp the coordinator then uses for every write. The records take that
   timestamp as their `created_at`, so an applied schema change has `created_at` equal to `applied_at`,
   and a load takes it inside the schema lock, so `created_at` keeps the order of the versions.
   When it fails, the load fails before it changes anything. Once it returns, the runner logs a
   warning for each migration of the candidate that has no cause.
2. The coordinator receives the application ID and puts it in `SchemaApplyMigrationData`. The flow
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
   the parent and marks both records `applied`, with `applied_at` equal to the application's `at`.
   When it raises, the coordinator rolls the update back as it does for a failed migration, and the
   load fails. When the schema change, its application or the parent is no longer stored, for example
   because the branch was deleted during the load, `mark_applied` returns false and `complete`
   raises `SchemaChangeRecordNotFoundError` (HTTP 422). The three status writes of the repository
   (`mark_applied`, `mark_failed` and `mark_failed_if_running`) each return whether they changed the
   records, and the recorder or the runner decides what a false result means.
4. When the update raises an `Exception`, the coordinator has already rolled back. The runner calls
   `fail` with the text of the error and raises the same exception again.
5. When the load is cancelled (`asyncio.CancelledError`) after `start` returned, the runner calls `fail_if_running` with
   the error `The schema load was cancelled before it completed` inside `asyncio.shield`, then lets
   the cancellation go on. `fail_if_running` changes the schema change only while it is `running`:
   a cancellation can arrive after the final step recorded the schema change as applied, and a
   cancelled load keeps its schema, so that schema change stays `applied` and the runner logs a
   warning. It leaves the migration records as they are: cancelling the request does not cancel
   the migration flow run on the task worker, which keeps writing the status of each migration.

A failure of `fail` itself is logged when it is one of `RECORD_WRITE_ERRORS`
(`core/schema_change/record_errors.py`: a `DatabaseError`, a `QueryError`, a `QueryTimeoutError` or
a `neo4j` `Neo4jError`), and the error of the load is raised. When the records were deleted during
the load, for example with the branch, `fail` returns false and the runner logs a warning without a
stack trace, because there is no record left to mark.

When the diff is not empty but the candidate has no operation, the runner calls the coordinator
with `application_id=None`, stores no schema change and logs a warning naming the branch. This
happens when `process()` calculates a value that differs from the stored schema, for example after
an upgrade changed `process()`: the file changed nothing, but the saved schema changes.

A merge and a rebase pass `application_id=None`, so their migrations use `NoRecordMigrationRecorder`
and they store no schema change.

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
mutation. Its schema change is created `applied`, and its application has no migration record. A
mutation whose diff is empty stores nothing.

## The order of the migrations

`core/migrations/schema/scheduler.py::MigrationScheduler` orders the migrations of one application,
and `core/migrations/schema/runner.py::SchemaMigrationRunner` runs them:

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

Schema change and application:

- `running`: by `start`, at the beginning of a load.
- `applied`: by `complete` at the end of a load, or directly by `record_applied` for a mutation. Only
  this status gets a version and a parent.
- `failed`: by `fail` (`SchemaChangeMarkFailedQuery`) when the update raises, or by
  `fail_if_running` (the same query) when the load is cancelled. The same statement stores the
  error on the application; `fail` also closes the migration records of the application.

Migration record:

- `waiting`: when the records are created, before any migration runs.
- `running`: when the task of its migration starts.
- `applied` or `failed`: from the result of its migration; `failed` when the result holds errors.
- When the load fails, `fail` sets an `applied` record to `rolled_back`, because the rollback
  removes what the migration wrote, a `waiting` record to `cancelled`, and a `running` record to
  `failed` with the error of the load added to its errors. A `failed` record keeps its status.
- When the load is cancelled, `fail_if_running` leaves the records as they are. The migration flow
  run keeps running on the task worker and sets each record from the result of its migration, so
  the records show what ran, even after the application is `failed`.

The enumerations also hold `staged` for a schema change, and `rolled_back` and `skipped` for an
application. No code sets them.

## What can still leave a record `running`

A schema change and its application stay `running` when:

- `fail` raises a record write error after its retries; the runner logs it and raises the error of
  the load;
- the process stops before the shielded write of `fail` runs;
- the load is cancelled while `start` creates the schema change, so the runner has no recording to
  mark `failed`.

The coordinator rolls back only on an `Exception`, and `asyncio.CancelledError` is not one. A
cancelled load therefore records a running schema change as `failed`, but the coordinator does not roll
back the schema and the data that the load wrote before the cancellation, nor cancel the
migration flow run. The rollback on cancellation belongs to the coordinator, which every schema
update uses, not to the records
([IFC-3637](https://opsmill.atlassian.net/browse/IFC-3637)). The migration records of a cancelled
load stay `waiting` or `running` when the task worker stops too.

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
code renumbers the schema changes of a branch.

## Deleting a branch

`core/branch/data_deleter.py::BranchDataDeleter.delete_branch_data` calls
`SchemaChangeRepository.delete_branch_schema_changes` once, with its batch size. The query
`SchemaChangeDeleteByBranchQuery` selects the schema changes by their `branch` property and deletes,
in this order, their migration records, their operations, their applications, and the schema
changes, each through a fixed pattern from the schema change, in
`CALL { ... } IN TRANSACTIONS OF $batch_size ROWS`. `DETACH DELETE` removes the edges from the
operations to the migration records with them. Each batch commits on its own, so the size of a
transaction does not depend on the number of operations of one schema change. A deletion that stops
part way leaves no record that its schema change does not reach, and running it again deletes the
rest. `IN TRANSACTIONS` needs an auto-commit transaction, which is how the deleter runs its queries.

The query does not follow `SCHEMA_CHANGE_HAS_PARENT`, so a schema change of the default branch that
is the parent of the first schema change of the deleted branch stays. The number that
`delete_branch_data` returns counts only the edges of its other steps.

## Reading the history

`graphql/queries/schema_change.py::InfrahubSchemaChange` reads the branch of the request. It lists
the schema changes by `created_at`, the most recent first, so a `running` or `failed` schema change
sits among the applied ones at the time it was created. Loads and dropdown or enum mutations create
and apply their schema change under the global schema lock, so on one branch this is also the order
of the versions. It pages them with `limit` (default 10, maximum 50) and `offset`. A `status` filter
that is an empty list returns no schema change. A request that selects `edges` runs the list query and the count
query, and a request that selects only `count` runs the count query alone.
Four nested fields are paged the same way, with a `count` of all their records:

- `operations` of a schema change, by position: default 50, maximum 500;
- `applications` of a schema change, by `at`, then `uuid`: default 10, maximum 50;
- `migrations` of an application, by position: default 50, maximum 500;
- `migrations` of an operation, by the `at` of the application, then its `uuid`, then the position
  of the migration: default 50, maximum 500. Each edge holds the `cause`, `STATED` or `DERIVED`. A
  migration with no recorded cause is listed under its application only.

They resolve through the loaders of `graphql/loaders/schema_change.py`: one loader for each field
and page of a request, so the records of every parent on the page that asks for the same page come
from one query. The migrations of the operations of every schema change on the page therefore come
from one `SchemaOperationMigrationPageQuery`, which starts from the `uuid` of each schema change. Each loader opens a read-only session of its own, because graphql-core resolves the
nested fields concurrently. The GraphQL types do not expose `format_version` of a schema change or
`nbr_migrations_executed` of a migration record, which the database holds.

The query is in `graphql/schema.py::QUERIES_REQUIRING_AUTHENTICATION`: it needs a logged-in account
and no other permission, and is refused to an anonymous user even when anonymous read access is on.
The checker pipeline finds the field among the root selections, including a field selected through a
top-level fragment, and refuses an anonymous request with a 401 before the query runs. The resolver
also raises `AuthorizationError` for a session that is not authenticated.
The error of an application and the errors of a migration are the text a load returned to its
caller, which can hold the text of a database exception.

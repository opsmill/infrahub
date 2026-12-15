# Staged Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-candidates.md](schema-change-candidates.md), [branch-status.md](branch-status.md), [async-tasks.md](async-tasks.md)

A staged schema change is a `SchemaChange` with the status `staged`: its operations are stored, and
nothing is applied to the schema or the data of the branch. Its impact is a `SchemaChangeImpact` of
type `staged`, linked to it by `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`, which holds what the operations
would migrate and which constraints would fail. A branch holds at most one staged schema change. The
records are described in [Schema Changes](schema-changes.md#the-records-and-their-edges), and the
apply in [Applying a Staged Schema Change](schema-change-apply.md). The code is in
`backend/infrahub/core/schema_change/staging/`.

## Staging

`POST /api/schema/stage` (`api/schema.py::stage_schema`) takes the files of a schema load and
answers `202` with the ID of the staged schema change, the ID of the task that calculates the
impact, the schema diff, and the warnings.

- The operations are built as a load builds them. The request reads the files and builds the
  candidate schema over the schema of the branch with the same functions as `POST /api/schema/load`
  ([Schema Change Candidates](schema-change-candidates.md)), so files that are not a valid update of
  the schema of the branch are refused with the error of a load, and the stored operations are the
  ones a load would store. The request runs no validation and no migration: the calculation does.
- Staging is refused while an apply of the staged schema change of the branch runs, and after one
  stopped ([refusals](schema-change-apply.md#refusals-while-an-apply-runs-or-after-it-stopped)). The
  check runs before the global schema lock, which an apply holds until it ends, and again under it.
  The statement that stages writes nothing when the staged schema change it replaces has a `running`
  application, and the request then refuses with the state of the apply that it reads again.
- The same branches are refused as for a load. `BranchStatusChecker.check` runs before the global
  schema lock and again under it, on the branch read from the database, because the branch can
  change while the request waits for the lock. The request needs `manage_schema`, and
  `edit_default_branch` on the default branch.
- Files that change nothing store nothing. When the diff is empty, or when its changes give no
  operation, the staged schema change that the branch holds stays, no event is sent, and
  `schema_change_id` and `task_id` are null.
- Staging replaces the staged schema change of the branch, with its impact, in the statement that
  creates the new one (`SchemaChangeRepository.stage_schema_change`), under the global schema lock.
- `SchemaChangeStagedEvent` is sent before the calculation is submitted, and also when the
  submission raises, because the event tells that the schema change is stored.

The mutation `SchemaChangeStagedImpactCalculate` replaces the impact of the staged schema change
with a `running` one and submits its calculation. It runs `BranchStatusChecker.check` and is in no
allowlist of [the GraphQL middleware](branch-status.md#1-graphql-middleware-catch-all), so it is
refused on a merged branch, on a branch that needs a rebase, and while a merge runs. It needs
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
  An impact that is `running` for longer than that time did not finish, and a recalculation replaces
  it.
- A calculation of a replaced impact stores nothing. It stops when the impact or the staged schema
  change is not stored, or when `set_impact_task_id` writes nothing, and each later write matches a
  `running` impact only.
- The schema is the one the database holds. `BranchSchemaReader` compares the hash of the schema in
  the registry with the stored hash of the branch, because a worker that missed a broadcast holds an
  older schema. When they differ, it reloads the schema, the cached branch, and the GraphQL schema
  together (`tasks/registry.py::reload_branch_registry`), under the local schema lock, so no reader
  pairs the new schema with the older hash. The impact stores the hash of the schema it used.
- Nothing is planned for operations that no longer fit ([Invalid operations and the schema
  error](#invalid-operations-and-the-schema-error)).
- One step is planned: a `direct` step from the schema of the branch, with no conflict resolution. A
  step that the planner refuses sets the impact to `failed` with the text of the refusal.
- The validations read the branch as it was isolated, and the migrations are counted at
  `calculated_at`, the time taken before the branch was read. The step is `passes` when every
  validation passed, and `would_fail` otherwise.
- Each migration is counted on a session of its own, `SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY`
  at a time, so `MigrationImpactCounter` refuses a database that is a transaction, whose writes
  those sessions would not read.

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
its counts, so the count and the write select the same nodes. For each kind, `kind_counts` holds the
number of nodes the migration would change (`node_count`) and the number of values it would delete
(`deleted_count`). A kind that several queries of the migration select gets the highest node count
of them, because they select the same nodes, and the sum of their deleted counts, because each query
deletes other values. A kind with no node to change has no entry.

Every migration is counted on the graph as it is at `calculated_at`, before any write. A migration
that selects nodes by what a migration that runs before it (in an earlier phase of
`core/migrations/schema/phases.py`, or earlier in the same phase in the order of
`core/migrations/schema/scheduler.py::migration_sort_key`) of the same schema change writes would be
counted before that write, and its count would not be what applying the schema change changes.
`staging/migration_dependency.py::MigrationCountDependencyDetector` finds these migrations from the
migrations of the candidate and the schemas before and after it. `SchemaChangeImpactBuilder` does
not count them: their record has no `kind_counts` entry and a `kind_counts_unknown_reason`, and
GraphQL returns `kind_counts` as null with the reason. The other migrations keep their counts. A
migration is not counted when a migration that runs before it:

| Earlier migration | Later migration not counted | Reason |
| --- | --- | --- |
| Renames a kind (`node.name.update`, `node.namespace.update`) | A migration of a later phase on the renamed kind, which selects by the new name, or on a generic that the kind inherits from before or after the change, which selects its profiles and templates from the kinds that use the generic | `kind_renamed` |
| Renames an attribute (`attribute.name.update`) | A migration of a later phase on the same kind: on that attribute, which selects it by the new name; on the previous name, such as the addition of a new attribute that takes it, whose count reads the graph before the rename; or on the kind as a whole (a schema path of type `node`, such as `node.uniqueness_constraints.update`) | `attribute_renamed` |
| Changes `inherit_from` (`node.inherit_from.update`) | A migration of a later phase on a generic that the kind gains or loses, whose label the nodes gain or lose in the kind update | `inheritance_changed` |
| Removes a kind (`node.remove`) | A migration of a later phase on the removed kind or on a generic that it inherits from, and a relationship removal whose peer is one of them, which would count values that the removal deleted | `kind_removed` |
| Renames a kind or changes its `inherit_from` | Another of these updates of the same kind, which runs after it in the same phase, in the order of `migration_sort_key` | The reason of the earlier migration: `kind_renamed` or `inheritance_changed` |

A migration that is alone on its kind and its field in the schema change is counted. Counting a
migration under the names before a rename is not implemented.

## Invalid operations and the schema error

The branch's schema can change after staging, so
`staging/operation_checker.py::StagedOperationChecker` compares the stored operations with the
schema of the branch before anything is planned. The applier does not compare the previous value of
an operation, so without this check an operation would be applied over a value that the schema owner
never viewed.

Each operation is compared with the schema after the operations before it, so an operation that an
earlier one of the same schema change makes valid is not reported. An operation that no longer fits
gives one entry of `invalid_operations`, with its position, a reason, and `current_value`:

| Reason | When | `current_value` |
| --- | --- | --- |
| `element_removed` | The kind, attribute, or relationship that the operation targets is not in the schema | Null |
| `value_changed` | The property, or the name of a kind that is renamed, differs from the previous value of the operation | The value in the schema |
| `element_exists` | The kind, attribute, or relationship that the operation adds, or the new name of a kind, is in the schema | The definition of the element on the branch |

A `value_changed` operation is still applied in memory, so the operations after it are compared with
the schema that the staged schema change would produce. The two other reasons leave the schema as it
is.

When every operation fits, the checker processes the resulting schema once
(`SchemaChangeApplier.finish`). Processing the schema after each operation would report a state
that the schema change only passes through, for example a relationship added before the kind it
points to. A `ValueError`, a `ValidationError`, or a `SchemaNotFoundError` of that processing
becomes `schema_error`, with the text that a schema load shows for it. Processing refuses, for
example, a removed kind that a relationship names as its peer, and a removed generic that a node
which stays in the schema still inherits from.

With an invalid operation or a schema error, the impact is completed as `done` with them and with no
step, because the counts would describe a schema that cannot exist. A schema error is not a `failed`
impact: `failed` means that the calculation raised an error, and a recalculation of a schema error
gives the same schema error until the branch's schema or the staged schema change differs.

A rebase does not update the names in a staged schema change, as it does for the applied ones ([What
a rebase writes](schema-changes.md#what-a-rebase-writes)). A staged schema change that names a kind
or a field that the default branch renamed is `out_of_date` after the rebase, and its recalculation
reports `element_removed`.

## Fields calculated when the impact is read

`out_of_date` and `data_changed` of `InfrahubSchemaChangeImpact` are not stored, because both
compare the impact with the branch as it is at the time of the read. They run their queries for one
impact: a branch holds one staged schema change, and `InfrahubSchemaChange` returns the schema
changes of one branch. Both read nothing for a `running` or `failed` impact, and are null.

- `out_of_date` reads the branch from the database, not from the registry of the worker, and is
  true when its `schema_hash.main` or its `branched_from` differs from the value that the impact
  stores (`models.py::SchemaChangeImpact.is_out_of_date`). A change of the data does not set it.
- `data_changed` comes from `staging/impact_data_change_reader.py::StagedImpactDataChangeReader`.
  It reads the kinds that the migration and validation records of the impact name, through
  `list_impact_record_kinds`, then asks `StagedDataChangeChecker` (`staging/data_change_checker.py`)
  whether the impact's branch or the global branch changed a node of one of these kinds after
  `calculated_at`. It is false for an impact with no record.

The check follows these rules:

- A renamed kind is read under its current name. A record names a kind as the staged schema
  change leaves it, and the nodes of the branch keep their current label until the schema change
  is applied. A kind that a `node_rename` operation renames is read under the name before the
  operation. A kind that the schema of the branch does not hold has no node and is left out.
- Only the branch and the global branch are read. A branch other than the default branch does
  not read the changes of the default branch, which the validations did not read either. A node
  is of a kind when its vertex has the kind as a label, which holds for its own kind and for each
  generic that its kind inherits from. A change to a peer of another kind is not read, although a
  constraint can involve it.
- A change is an edge of the node that started after `calculated_at`: `IS_PART_OF`,
  `HAS_ATTRIBUTE` and `IS_RELATED` of the node vertex, and `HAS_VALUE`, `IS_PROTECTED`,
  `HAS_SOURCE` and `HAS_OWNER` from its attributes and relationships. Some changes only set `to`
  on an edge and write none: removing a relationship on the default branch ends its `IS_RELATED`
  edges, and clearing the source or the owner of an attribute or of a relationship ends its
  `HAS_SOURCE` or `HAS_OWNER` edge on the default branch, and on a branch when that branch wrote
  the edge (`AttributeClearNodePropertyQuery`, `RelationshipUpdatePropertyQuery`). An edge of these
  three types whose `to` is after `calculated_at` and whose `from` is not also counts.
  `test_edges_of_a_change.py` runs the checker after each kind of change, on a branch and on the
  default branch.
- `DataChangedQuery` starts from the range indexes on `from` of each edge type, and on `to` of the
  three types above, with one `MATCH` and one `USING INDEX SEEK` for each, because the planner
  otherwise seeks the edges that started before the time. The reads have no order, and the result
  needs none: an edge read that changed such a node is a real change, and a false result needs every
  changed edge to be read, which the second read below checks, so which edges are read decides only
  between true and null. It keeps the edges of the branch and of `-global-`, in a filter of its own
  so that the planner does not expand the edges of other branches, maps each edge to its node
  (either end of an edge of the node vertex, or the node of the attribute or relationship that a
  property edge starts from), keeps a node that has one of the kinds as a label predicate in the
  pattern, and stops at the first match.
- The indexes hold the edges of every branch, and no index holds `branch` and `from` together, so
  the query reads the edges that every branch wrote after the calculation. It reads at most
  `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT` edges, whatever their branch and their kind. When
  none of them changed a node of the kinds and more edges changed after the calculation,
  `data_changed` is null: when no edge matched, the query reads the edges again, up to one more
  than the limit, to tell; that read does not map the edges, and took about half the time of the
  first one in the benchmark. The limit bounds the edges read from the indexes; each edge read then
  leads to at most two nodes.
- A start from the labels of the kinds reads the nodes of the kinds on every branch, so on a kind
  with many nodes it reads all of them before a node that a branch created, because the label index
  is ordered by the internal ID; and it expands every edge of each node, which a kind with many
  peers makes large. The start from the edges reads in proportion to what every branch wrote after
  the calculation instead.

## The staged schema view

`GET /api/schema`, `GET /api/schema/summary` and `GET /api/schema/{schema_kind}` take `staged=true`
to describe the schema that the staged schema change of the branch would produce, in the response
model of the call without it and with the same access rule.
`staging/staged_schema.py::StagedSchemaProvider.get` gives them that schema:

- It reads the stored `schema_hash` of the branch, the stored `schema_hash` of the default branch and
  the ID of the staged schema change of the branch in one statement
  (`SchemaChangeStagedVersionQuery`), on every request. A branch with no staged schema change raises
  `StagedSchemaChangeNotFoundError` (404).
- It returns the cached schema when the entry of the branch was built from the same two hashes and
  the same ID, so a request never serves a replaced, discarded or applied change, even when this
  process missed the broadcast below. The hash of the default branch is part of the check because
  processing reads the schema of the default branch, for example to find a number pool.
- Otherwise it reads the staged schema change, then the schemas of the branch and of the default
  branch through `BranchSchemaReader.read_copy`, which copies each schema with
  `SchemaBranch.duplicate_with_own_cache` under the schema lock of the process, in the same step as
  the read. A refresh of the registry changes its schemas in place, and
  `SchemaManager.purge_inactive_branches` deletes from the registry's node cache every node that no
  branch of the registry uses, so the view never works on the registry's own objects.
- `StagedOperationChecker` checks the operations and processes the result once, and returns that
  schema when it finds no problem. The checker of the view processes with `SavedSchemaProcessor`,
  which first deletes every kind marked absent, stored kinds included; the calculation of the impact
  keeps `SchemaBranchProcessor`. Processing alone keeps a removed kind that has an ID, because the
  apply deletes it when it saves the schema. The view is therefore the schema that the endpoints
  return after the apply, but for the IDs and for a removed kind read alone (last item below): a
  kind, attribute or relationship that the change adds has no ID. `id` is part of the hash of a
  kind, which leaves out only `attributes` and `relationships`, so the hash of an added kind, the
  hash of a kind that gains an attribute or relationship, and the `main` hash of the branch differ
  from those after the apply. Because the view processes the schema without the removed kinds, a
  node that still inherits from a removed generic is a schema error of the view.
- An invalid operation or a schema error raises `StagedSchemaChangeInvalidError` (422), with one
  entry of `errors` for each invalid operation, whose extensions hold its position, reason and
  `current_value`, or with the schema error. Each message ends with the next step: stage the file
  again against the current schema of the branch, or discard the staged schema change. The cache
  keeps its earlier entry.
- `SchemaBranch.purge_unused_cache_entries` then deletes from the node cache of the copy every node
  that none of its kinds uses, so an entry does not hold the node cache of every branch.
- A kind that the staged schema does not have, a removed kind included, gives the 422 that the call
  without `staged` gives for an unknown kind. Without `staged`, `SchemaManager.get` reads a kind that
  the branch lacks from the default branch, so after the apply `GET /api/schema/{schema_kind}` on a
  branch other than the default branch returns the default branch's definition of a removed kind
  when the default branch has it, where `staged=true` gave 422.

Each process keeps at most one entry for each branch, in
`staging/staged_schema_cache.py::StagedSchemaCache`, a process-global that
`staging/staged_schema_cache_registry.py::get_staged_schema_cache` builds on first use. The cache has
no size limit: a newer build replaces the entry of its branch, and the entry is dropped when the
branch holds another staged schema change or none (below). A first request processes the schema
once, in the operation check; a later request with the same hashes and ID returns the entry.

The broadcast `RefreshRegistryStagedSchema` (`refresh.registry.staged_schema`, under the
`refresh.registry.*` binding of every API server and task worker) drops the entry of a branch in
every process. Every event after which a branch holds another staged schema change, or none, sends
it in its `get_messages`, with the `initiator_id` of the sender. Its handler skips a message of its
own process, so each sender drops its own entry before it sends the event. A lost broadcast leaves an
entry in memory, which the check of the hashes and the ID never serves.

## Discarding

The mutation `SchemaChangeStagedDiscard` takes `schema_change_id`, the ID of the staged schema
change that the user reviewed, and calls
`staging/discarder.py::StagedSchemaChangeDiscarder.discard`. It deletes that schema change and its
impact in one statement (`SchemaChangeRepository.discard_staged_schema_change`) when it is still the
staged one of the branch. When the statement deleted nothing, the discarder reads the staged schema
change of the branch again to choose the error: `StagedSchemaChangeNotFoundError` when the branch
stages none, `StagedSchemaChangeReplacedError` (409) when it stages another one, and the refusal of
a running apply when it still stages the same one, because then an apply of it was `running` when
the statement ran and ended, refused or failed, before the second read.

- It is allowed on a branch that needs a rebase, and while a merge runs or waits for its recovery,
  through the allowlists of [the GraphQL
  middleware](branch-status.md#1-graphql-middleware-catch-all), because it writes only the records
  and changes neither the schema nor the data of the branch. It is refused on a merged branch, which
  accepts no change.
- It needs `manage_schema`, as the other requests do.
- It is refused while an apply runs and after an apply stopped. The statement deletes nothing while
  the application of an apply is `running`, so the mutation reads the state of the apply before the
  statement, and again when the statement deleted nothing.
- The statement, not a read before it, checks that the schema change is the staged one of the
  branch, because a staging can replace the staged schema change between the read and the
  statement. Without the ID, a discard could delete a schema change that its user did not review.
- `SchemaChangeDiscardedEvent` holds the ID of the request, which is the schema change that the
  statement deleted.
- A calculation that still runs stores nothing, because its writes match a `running` impact that is
  still linked to its schema change.

## The statements of a staged schema change and its impact

`SchemaChangeRepository` (`StagedSchemaChangeReader` is the protocol of the read) writes and reads
the staged schema change. The statements of an apply are in [Applying a Staged Schema
Change](schema-change-apply.md#the-records-of-an-apply).

- `stage_schema_change` (`SchemaChangeStageQuery`): in one statement, deletes the staged schema
  change that the branch holds, then creates the new one (source `user`, the summary built from its
  operations), its operations, and a `running` impact linked to it. The deletion takes the
  operations of the replaced schema change, its impact with the step and records of the impact, and
  each `apply` application that holds a step of it, with the steps of that application and their
  records. The applied schema changes of the branch and the staged schema change of another branch
  are not matched. It returns the IDs of the new schema change and of the new impact. When a
  `running` `apply` application holds a step of the staged schema change it would replace, it
  deletes and creates nothing, and returns `None`.
- `get_staged_schema_change` (`SchemaChangeStagedQuery`): the staged schema change of a branch with
  its operations in the order of position, and the `at` of a `running` `apply` application that
  holds a step of it, or `None` for that time. A branch with no staged schema change gives `None`.
- `discard_staged_schema_change` (`SchemaChangeStagedDiscardQuery`): in one statement, deletes the
  schema change of the ID given with what a new staging deletes, when it is the staged schema change
  of the branch, and returns whether it deleted it. It starts from the `uuid` of the schema change.
  It deletes nothing when the schema change is not `staged` on that branch (another one replaced it,
  it was applied, or it is staged on another branch), or when a `running` `apply` application holds
  a step of it.

`impact_repository.py::SchemaChangeImpactRepository` (`StagedImpactStore` is its protocol):

- `replace_staged_impact` (`SchemaChangeImpactReplaceQuery`): deletes the `staged` impact of the
  branch with its step and records, and creates a `running` one linked to the staged schema change.
  When the schema change given is not stored, is of another branch, or is not `staged`, it returns
  `None` and writes nothing. Unless `allows_running_apply` is set, it also writes nothing when a
  `running` `apply` application holds a step of the schema change: a recalculation sets it to false,
  and an apply, which replaces the impact of the schema change it applies, sets it to true.
- `complete_impact` (`SchemaChangeImpactCompleteQuery`): sets the impact to `done` with
  `calculated_at`, `branched_from`, and `schema_hash`. Given a built impact, it stores one step
  (direction `direct`, position 0, no `at`, the status given, linked to the impact and to the staged
  schema change), the migration records of the step with the status `planned` and their
  `kind_counts`, and its validation records, each with at most
  `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` failing nodes. Each record gets one cause edge from
  the operation of the staged schema change at the position of each cause; a cause whose position is
  not stored creates no edge. Given invalid operations or a schema error in place of a built impact,
  it stores them and no step.
- `fail_impact` (`SchemaChangeImpactFailQuery`): sets the impact to `failed` with the error.
- `set_impact_task_id` (`SchemaChangeImpactTaskQuery`): stores the ID of the task that calculates
  the impact as `task_id`.
- `get_impact` and `get_schema_change_impacts`: one impact by its ID, and the impact of each schema
  change of a set by the ID of the schema change.

A new impact holds `calculated_at` (the time it was requested), `calculated_by`, the hash of no
conflict resolution as `resolutions_hash`, no refusal, and no `task_id`. `invalid_operations` is
JSON text, `[]` when none: each entry holds the `position` of the operation in the staged schema
change, the `reason` (`element_removed`, `value_changed`, or `element_exists`), and `current_value`.
The impact stores no schema diff: the response of the staging returns it, and the migrations and
validations of the impact, with their causes, describe what the change does.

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
because a status read before the wait is not read again: a statement that waited behind one that set
the schema change to `applied` then deletes nothing.

`SchemaChangeImpact.__post_init__` raises `ValueError` for the field combinations that no write
produces:

- A `running` impact with `branched_from` or `schema_hash`;
- `schema_error` together with `invalid_operations`.

`complete_impact` raises `ValueError` before any write when it is given a built impact together with
invalid operations or a schema error, none of the three, a schema error together with invalid
operations, or a built impact that does not hold exactly one step.

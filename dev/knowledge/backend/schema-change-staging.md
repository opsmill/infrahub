# Staged Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-candidates.md](schema-change-candidates.md), [schema-change-apply.md](schema-change-apply.md), [branch-status.md](branch-status.md), [async-tasks.md](async-tasks.md)

A staged schema change is a `SchemaChange` with the status `staged`: its operations are stored, and
nothing is applied to the schema or the data of the branch. Its impact is a `SchemaChangeImpact` of
type `staged`, linked to it by `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`, which holds what the operations
would migrate and which constraints would fail. A branch holds at most one staged schema change. The
records are described in [Schema Changes](schema-changes.md#the-records-and-their-edges), and the
apply in [Applying a Staged Schema Change](schema-change-apply.md). The code is in
`backend/infrahub/core/schema_change/staging/`.

## Staging

`POST /api/schema/stage` takes the files of a schema load and answers `202` with the ID of the
staged schema change, the ID of the task that calculates the impact, the schema diff, and the
warnings. The request checks the branch and the permissions and reads the files. Under the global
schema lock, it reads the branch, builds the candidate and stores the staged schema change; after
the lock, it sends the event and submits the calculation.

- The candidate is built over the schema that the database holds. Before it builds the candidate,
  the request reloads the registry of the worker when it holds an older schema of the branch or of
  the default branch (`BranchSchemaReader.refresh_registry`, which makes no copy: the global schema
  lock holds the local schema lock, so no reload changes the schema while the candidate is built).
- The operations are built as a load builds them. The request reads the files and builds the
  candidate schema over the schema of the branch with the same functions as `POST /api/schema/load`
  ([Schema Change Candidates](schema-change-candidates.md)), so files that are not a valid update
  of the schema of the branch are refused with the error of a load, and the stored operations are
  the ones a load would store. The request runs no validation and no migration: the calculation
  does.
- Staging is refused while an apply of the staged schema change runs, and after one stopped
  ([refusals](schema-change-apply.md#refusals-while-an-apply-runs-or-after-it-stopped)), before the
  global schema lock, which an apply holds until it ends, and again under it, after the branch is
  read again and before the candidate of the files is built. So an apply that starts while the
  request waits for the lock refuses the request even when the files are invalid. When the
  statement that stages finds a `running` apply, it writes nothing, and the request refuses with
  the state of the apply that it reads again.
- The same branches are refused as for a load. `BranchStatusChecker.check` runs before the
  global schema lock and again under it, on the branch read from the database, because the branch
  can change while the request waits for the lock. The request needs `manage_schema`, and
  `edit_default_branch` on the default branch.
- Files that change nothing store nothing. When the diff is empty, the staged schema change that
  the branch holds stays, no event is sent, and `schema_change_id` and `task_id` are null.
- Files whose changes give no operation are refused. When the diff is not empty and the candidate
  has no operation, the request fails with `SchemaChangeWithoutOperationError` (422), whose message
  says that this is an error in Infrahub to report. Nothing is staged, the staged schema change
  that the branch holds stays, and no event is sent.
- Staging replaces the staged schema change of the branch, with its impact, in the statement
  that creates the new one (`SchemaChangeRepository.stage_schema_change`), under the global schema
  lock.
- `SchemaChangeStagedEvent` is sent before the calculation is submitted, and also when the
  submission raises, because the event tells that the schema change is stored. When the event
  cannot be sent, the error is logged and the calculation is still submitted.
- When the submission raises and the submitter sets the impact to `failed`, the request still
  answers `202`, with the ID of the staged schema change and `task_id` null, because the impact
  reports the error. When setting the impact to `failed` raises too, the impact stays `running`
  with no task and no error, so the request fails with the error of the submission (`500`); the
  schema change stays staged.

The mutation `SchemaChangeStagedImpactCalculate` replaces the impact of the staged schema change
with a `running` one and submits its calculation. It runs `BranchStatusChecker.check` and is in no
allowlist of [the GraphQL middleware](branch-status.md#1-graphql-middleware-catch-all), so it is
refused on a merged branch, on a branch that needs a rebase, and while a merge runs. It needs
`manage_schema`, and `edit_default_branch` on the default branch (`DefaultBranchPermissionChecker`
refuses every mutation there without it), and raises `StagedSchemaChangeNotFoundError` (404) when
the branch holds no staged schema change. It is refused while an apply runs and after one stopped;
when the statement that replaces the impact finds a `running` apply, it writes nothing, and the
mutation reads the state of the apply again.

Both requests submit the flow through
`staging/calculation_submitter.py::StagedImpactCalculationSubmitter`, so that a `running` impact
always has a task or is replaced by a recalculation:

- When the submission raises, the submitter sets the impact to `failed` with
  `SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR` and returns the error of the submission, with
  whether the impact is left `running`. When `fail_impact` raises too, that error is logged and the
  impact stays `running`. The mutation raises the error of the submission in both cases; the
  staging request raises it only when the impact is left `running`.
- A cancellation of the request does not stop the submission
  (`cancellation.py::finish_despite_cancellation`): the impact has a task or is `failed` before the
  cancellation is raised. The staging request runs the whole staging in one
  `finish_despite_cancellation` call: the global schema lock, the read, the store, the event and
  the submission. A cancellation that arrives after the database stored the schema change, even
  before the store returns, therefore still sends the event and submits the calculation. The lock
  is taken in that call too, because a lock belongs to the task that took it. The mutation runs
  the replacement of the impact and the submission in one call
  (`StagedImpactCalculationSubmitter.recalculate`), for the same reason.

The submission tags the run with the branch (`WorkflowTag.BRANCH`), so the task queries filtered by
branch return the run before it starts. The run is named "Calculate the impact of the staged schema
change", without the branch, and its `branch_name` parameter names the branch.

## How the impact is calculated

`staging/calculator.py::StagedImpactCalculator.calculate` runs in the flow
`schema-change-staged-impact-calculate`, and changes neither the schema nor the data of the branch.

- One calculation runs on a branch at a time. It holds the lock of the branch in the namespace
  `schema-change-staged-impact`, with a time to live of
  `SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS`, and renews the lock
  `LOCK_RENEWALS_PER_TTL` times per time to live while it runs (`lock.py::RedisLock`, through
  `registry.get(..., renew=True)`), so a calculation that runs longer keeps the lock. The registry
  raises `ValueError` when a lock that exists in the process is asked for with another time to
  live or renewal. The time to live only releases the lock of a worker that stopped. An impact
  that is `running` for longer than that time can still be running. An impact whose calculation
  stopped before it could store its result is also left `running`: its worker stopped, the
  calculation was cancelled, or `fail_impact` raised after the submission or a stage raised. A
  recalculation replaces it and waits for the lock.
- A renewal that fails is logged and tried again at the next interval. When the key no longer
  holds the token of the calculation, because the lock expired, the renewal stops and the
  calculation runs on without the lock; a recalculation that took the lock in the meantime
  replaced its impact, so it stores nothing.
- A calculation of a replaced impact stores nothing. It reads the staged schema change and stops
  when the branch holds none, or when `set_impact_task_id` writes nothing because the impact is not
  stored, is no longer running, or its staged schema change is not stored, so a staging that
  replaces the schema change between the read and the write still stops it. Each later write
  matches a `running` impact only.
- The schema is the one the database holds. `BranchSchemaReader` compares the hash of the schema
  in the registry with the stored hash of the branch, because a worker that missed a broadcast holds
  an older schema. When they differ, it reloads the schema, the cached branch, and the GraphQL
  schema together (`tasks/registry.py::reload_branch_registry`), under the local schema lock, so no
  reader pairs the new schema with the older hash. It returns a copy of the schema
  (`SchemaBranch.duplicate`), made under that lock, because a later reload in the worker changes
  the schema of the registry in place while the calculation awaits its validations. A calculation
  on a branch other than the default branch reads, and copies, the schema of both branches. The
  impact stores the hash of the schema it used. `refresh_registry` runs the same check and
  reload, takes the local schema lock only to reload, and returns the schema of the registry
  without a copy, for a caller that does not await while it uses the schema.
- Nothing is planned for operations that no longer fit
  ([Invalid operations and the schema error](#invalid-operations-and-the-schema-error)).
- One step is planned: a `direct` step from the schema of the branch, with no conflict
  resolution. A step that the planner refuses sets the impact to `failed` with the text of the
  refusal.
- The validations read the branch as it was isolated, and the migrations are counted at
  `calculated_at`, the time taken before the branch was read. The step is `passes` when every
  validation passed, and `would_fail` otherwise.
- How each planned migration is counted, and which migrations are not, is in [The counts of a
  planned migration](schema-change-recording.md#the-counts-of-a-planned-migration).
- Each migration is counted on a session of its own,
  `SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY` at a time, so `MigrationImpactCounter` refuses a
  database that is a transaction, whose writes those sessions would not read.

When a stage raises an `Exception`, the calculator logs it with the `infrahub.tasks` logger, so the
log of the task holds it, and sets the impact to `failed` with a fixed text that names the stage:
reading the branch and its schema, which also covers reading the staged schema change and storing
the task, checking the operations, planning the schema change, running the validations, counting the
migrations, or storing the impact (the `SCHEMA_CHANGE_STAGED_IMPACT_*_ERROR` constants of
`core/schema_change/constants.py`, apart from the one of a calculation that did not start). The
impact never stores the text of the exception, which can hold details of the database. When
`fail_impact` itself raises, `calculate` raises that error and the impact stays `running`. A
cancellation is not caught, and also leaves the impact `running`.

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
| `element_removed` | The kind, attribute, or relationship that the operation targets is not in the schema, or the target has no property at the path that the operation sets, for example a parameter of the previous kind of an attribute whose kind the branch changed | Null |
| `value_changed` | The property, or the name of a kind that is renamed, differs from the previous value of the operation | The value in the schema |
| `element_exists` | The kind, attribute, or relationship that the operation adds, or the new name of a kind, is in the schema | The definition of the element on the branch |

A `value_changed` operation is still applied in memory, so the operations after it are compared
with the schema that the staged schema change would produce. The two other reasons leave the schema
as it is. The checker reads the property path on the target before it compares or applies the
operation, so an operation that the applier cannot set gives an entry, not a `failed` impact.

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

A rebase does not update the names in a staged schema change, as it does for the applied ones
([What a rebase writes](schema-changes.md#what-a-rebase-writes)). A staged schema change that names
a kind or a field that the default branch renamed is `out_of_date` after the rebase, and its
recalculation reports `element_removed`.

## The impact and the expected version in GraphQL

The `InfrahubSchemaChange` query gives a staged schema change its `impact` and its
`expected_version`; both are null for every other schema change, and the resolvers read nothing for
them.

- `impact` comes from one loader for all the schema changes of the page
  (`SchemaChangeImpactRepository.get_schema_change_impacts`). It returns the stored fields, and
  `steps` by position (default 10, maximum 50), whose migrations, validations, and failing nodes
  resolve as those of a step of an application. `SchemaChangeHistoryReader.list_impact_steps`
  returns a page of the steps of each impact with their count; an impact without a step has a count
  of 0, and an impact that is not stored has no key. `list_impact_record_kinds` returns, for each
  impact, the kinds that the migration and validation records of its steps name (`schema_kind`), in
  alphabetical order; an impact without a record has no kind.
- `expected_version` is `SchemaChangeVersionResolver.resolve_next` for the branch of the request,
  read with no lock. The branch is read from the database, because the version of a branch with no
  applied schema change depends on its `branched_from`, which a rebase on another worker changes.
- `out_of_date` and `data_changed` are calculated at each read, from the branch as it is then
  ([Fields calculated when the impact is read](#fields-calculated-when-the-impact-is-read)).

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
  operation. A kind that the stored schema of the branch does not hold has no node and is left out;
  the check reads the schema through `BranchSchemaReader.refresh_registry`.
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

- It is allowed on a branch that needs a rebase, and while a merge runs or waits for its
  recovery, through the allowlists of
  [the GraphQL middleware](branch-status.md#1-graphql-middleware-catch-all), because it writes
  only the records and changes neither the schema nor the data of the branch. It is refused on a
  merged branch, which accepts no change.
- It needs `manage_schema`, and `edit_default_branch` on the default branch, as the other
  requests do.
- It is refused while an apply runs and after one stopped, from a read of the state of the apply
  before the statement, which deletes nothing while an apply is `running`.
- The statement, not a read before it, checks that the schema change is the staged one of the
  branch, because a staging can replace it between the read and the statement. Without the ID, a
  discard could delete a schema change that its user did not review.
- `SchemaChangeDiscardedEvent` holds the ID of the request, which is the schema change that the
  statement deleted. When the event cannot be sent, the error is logged and the mutation still
  returns `ok`, because the discard is written and a retry would raise
  `StagedSchemaChangeNotFoundError`.
- A calculation that still runs stores nothing, because its writes match a `running` impact
  that is still linked to its schema change.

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
  are not matched. It returns the IDs of the new schema change and of the new impact, or `None`,
  with no write, when a `running` `apply` application holds a step of the one it would replace. The
  statement locks nothing when the branch holds no staged schema change, so two stagings of one branch that
  run at the same time would each create one: the caller does not stage on one branch twice at the
  same time.
- `get_staged_schema_change` (`SchemaChangeStagedQuery`): the staged schema change of a branch with
  its operations in the order of position, and the `at` of a `running` `apply` application that
  holds a step of it, or `None` for that time. A branch with no staged schema change gives `None`.
  When two stagings ran at the same time and the branch holds two staged schema changes, it reads
  the one with the latest `created_at`, then the highest `uuid`; the index on `SchemaChange(branch)`
  finds the staged schema changes of the branch, and no index on `created_at` is needed to order
  them.
- `discard_staged_schema_change` (`SchemaChangeStagedDiscardQuery`): in one statement, deletes the
  schema change of the ID given with what a new staging deletes, when it is the staged schema change
  of the branch, and returns whether it deleted it. It starts from the `uuid` of the schema change,
  and deletes nothing when the schema change is not `staged` on that branch, or when a `running`
  `apply` application holds a step of it.

The query orders the operations by `position` in Cypher, and the serializer raises `ValueError`
when the positions it reads are not 0 to the number of operations minus 1, in order.
`SchemaChangeAppliedListQuery` orders the operations of each applied schema change the same way.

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
  change of a set by the ID of the schema change. A schema change has at most one impact: a staging
  creates its impact on a new schema change, and a replacement locks the schema change and deletes
  every `staged` impact of the branch before it creates one. `get_schema_change_impacts` raises
  `ValueError` when it reads a second impact of one schema change.

A new impact holds `calculated_at` (the time it was requested), `calculated_by`, the hash of no
conflict resolution as `resolutions_hash`, no refusal, and no `task_id`.
`invalid_operations` is JSON text, `[]` when none: each entry holds the `position` of the operation
in the staged schema change, the `reason` (`element_removed`, `value_changed`, or `element_exists`),
and `current_value`: `null` for `element_removed`; for `value_changed`, the value of the property, or
the name and the namespace of the node for a rename of a node; for `element_exists`, the definition
of the element. The impact stores no schema diff: the response of the staging returns it, and the
migrations and validations of the impact, with their causes, describe what the change does.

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
produces, with one rule for each status and one for every impact:

- A `running` impact holds no `branched_from`, `schema_hash`, `invalid_operations`, `schema_error`
  or `error`.
- A `done` impact holds `branched_from` and `schema_hash`, and no `error`.
- A `failed` impact holds `error`, and no `branched_from`, `schema_hash`, `invalid_operations` or
  `schema_error`.
- No impact holds `schema_error` together with `invalid_operations`.

The serializer builds the impact that it reads through these rules, so a stored impact that breaks
one cannot be read.

`complete_impact` raises `ValueError` before any write when it is given a built impact together with
invalid operations or a schema error, none of the three, a schema error together with invalid
operations, or a built impact that does not hold exactly one step.

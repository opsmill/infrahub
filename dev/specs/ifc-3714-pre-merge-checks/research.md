# Research: pre-merge schema checks in place of the Schema Integrity check

**Feature**: `ifc-3714-pre-merge-checks` | **Date**: 2026-12-17 | **Spec**: [spec.md](spec.md)

Code read: this branch at `bd2ff5462e`, and the static contract on
`ifc-3714-before-merge-static-result` at `5c81003379`. Each decision names the code it relies on as
`module::symbol`.

The owner decided R3, R5, R7, R10 and R11 on 2026-12-17, and the specification now holds each of them. They are listed in [plan.md](plan.md#decisions-taken-with-the-owner-on-2026-12-17).

## R1. The static contract is not on this branch

**Finding**: the base `bd2ff5462e` does not hold the seven commits of the static contract
(`d576ebc4ed` to `5c81003379`). On this branch `InfrahubSchemaChangeImpact` has no `refusals`, no
`merge_application`, and `InfrahubSchemaChangeStep` has no `target_version`; the query
`InfrahubSchemaChangeBeforeMergeResult` and the mutation `SchemaChangeBeforeMergeResultCalculate` do
not exist. `git merge-tree HEAD 5c81003379` reports two conflicts, both in generated front-end files
(`frontend/app/src/shared/api/graphql/generated/graphql-cache.d.ts` and `graphql-env.d.ts`).

**Decision**: merge `ifc-3714-before-merge-static-result` into this branch as the first task,
regenerate the two generated files, then replace the example resolvers with resolvers that read the
stored records and delete `backend/infrahub/graphql/static_before_merge/`.

**Rationale**: the front-end team builds against that branch, so the type names, field names and
descriptions must stay the ones it holds. A merge keeps one history, so a later merge of the static
branch into `develop` or into this branch does not conflict on the same lines.

**Alternatives considered**: copy the type changes by hand (two copies of the same lines, which
conflict later); cherry-pick the seven commits (same content under new commit IDs, same later
conflict).

## R2. One calculation for the merge and for the pipeline, in two parts

**Finding**: `core/merge/schema_gate.py::MergeSchemaGate.check` raises at the first refusal and keeps
nothing for a reader. `core/merge/before_merge_check.py::UnstoredBeforeMergeCheck` returns the
validation outcomes of the `branch_on_default` steps. `core/merge/graph_merger.py::GraphMerger`
runs `MergeConstraintValidator.validate` after the gate. The diff is read in four places: the plan
(`SchemaConflictResolutionReader`), `RenamedFieldChangeDetector`, the node field summaries and the
conflicted fields of `MergeConstraintValidator`.

**Decision**: the calculation is three components in `core/schema_change/before_merge/`, each with
one entry method, used by the merge gate and by the runner of the pipeline flow:

- `reader.py::BeforeMergeReader.read(source_branch, destination_branch)` reads everything that
  comes from the diff and the stored records: the plan (`MergeSchemaPlanBuilder.build`), the
  refusals of `RenamedFieldChangeDetector` and `RenamedKindNodeChangeDetector`, the staged schema
  change of the branch (R6), the constraints that the data diff raises and the conflicted fields,
  and the facts of R8. It returns a frozen `BeforeMergeReading`. The node IDs of the two migration
  scopes (R7) are read by a separate component with one entry method, because the merge needs them
  only when it counts. The runner calls it under the diff lock, after the reader.
- `step_validator.py::BeforeMergeStepValidator.validate(reading)` runs the validations of each
  `branch_on_default` step that has a candidate (through the existing `BeforeMergeCheck`) and the
  data-diff constraints when the plan has a final schema. It returns a frozen
  `BeforeMergeValidation`: the steps with their status and outcomes, and the data-diff validation
  outcomes.
- `migration_counter.py::BeforeMergeMigrationCounter.count(reading, validation)` counts the
  migrations of the steps of both directions (R7) and returns `BeforeMergeMigrationCounts`.

`BeforeMergeResult` holds the three. `record_builder.py::BeforeMergeRecordBuilder` turns it into the
records that the repository stores. The components depend on protocols, so that `core/merge` is
imported only by the factories.

`MergeSchemaGate.check` runs under the diff lock and raises at its first refusal (R3), in the order
it uses today: a refused step and the two detectors, the data conflict gate, a failed validation.
It calls the reader first and the step validator only after the data conflict gate. When the
validations refuse the merge, it reads the node IDs of the two migration scopes, calls the
migration counter and stores the records (R4). `GraphMerger` raises
`MergeConstraintsViolatedError` from the result that the gate returns, as today. The refusal for a
refused step or a detector lists every refusal that the reader returned (FR-021).

The refusals of the two detectors that the result stores name the number of nodes and no node ID
(FR-022). Each refusal record holds `node_ids` and `nodes_total` apart from `message`
(`replay/renamed_field_detector.py`, `replay/renamed_kind_node_detector.py`), so each detector
gains a second text built from `nodes_total`, and `BeforeMergeReading` holds that text. The gate
raises with `message`, as today. The `error` of a step that is `CONFLICT` comes from the refusal of
the plan; the task that stores it checks that this text holds no node ID.

`MergeConstraintValidator` is split to match: `read_constraints(plan)` (diff reads) and
`validate(constraints, conflicted_fields)`; its result gains `validations`, one
`ValidationOutcome` for each constraint, built by the function that
`StepValidationRunner` uses today for a response (moved out of the class so both call it).

**Rationale**: FR-004 and SC-001 need the same plan and the same validations in both places. The
same components, with no entry-point switch, cannot give two answers. Three components rather than
one class with two methods give each one reason to change, and let the runner write a stage
between two calls (R9) without passing a stage writer into the calculation.

**Alternatives considered**: a second calculation for the pipeline that copies the order of the gate
(the two would disagree again after the next change to the gate); a calculation that raises as the
gate does and a wrapper that catches (the result would hold only the first refusal).

## R3. The calculation of the checks goes on after a refusal, and the merge stops at its first one (agreed by the owner on 2026-12-19, FR-021)

**Finding**: the gate stops at the first refusal. The example "refused" of the static contract holds
a refusal of the merge as a whole together with steps `PASSES`, `CONFLICT` and `NOT_CHECKED`.

**Decision**: the calculation that the checks request runs every check that it can run:

- a step before a refused step is validated; the refused step is `CONFLICT` with its refusal in
  `error`; the steps after it are `NOT_CHECKED`;
- the two detectors run whatever the plan holds, if they accept a plan with a refused step (to
  verify in the first task that touches them; if one does not, it runs only for a plan with no
  refused step, and the plan records it);
- the data-diff constraints run only when the plan has a final schema, so `data_validations` is
  empty for a plan with a refused step;
- a `default_on_branch` step runs no validation, as in the merge: it is `PASSES`, or `SKIPPED` when
  it applies no operation, `CONFLICT` or `NOT_CHECKED`. Its migrations are counted (R7).

The merge runs only the checks that its decision needs, and stops at its first refusal:

- it reads the plan and the refusals of the two detectors. When a step is refused or a detector
  returns a refusal, it refuses with every refusal that it read, the refused steps first;
- it calls the data conflict gate;
- it runs the validations of the steps and of the data-diff constraints, and refuses for a failed
  one. Only this refusal stores a pre-merge result (R4).

A merge refused before its validations stores no pre-merge result. Its merge application holds the
refusal (FR-014).

**Rationale**: the reviewer fixes every problem in one pass from the result of the checks (User
Story 1). The merge holds the global graph lock, so a check that its decision does not need delays
every other merge, rebase and schema load. The pre-merge result records what a merge is expected
to do, and the merge application records what the merge did; a refusal is what the merge did.

**Cost**: after a merge refused before its validations, the stored result can be older than the
refusal, or absent. The reviewer requests a calculation to read every problem.

**Alternatives considered**: go on after a refusal in the merge too, so that the result reads the
same whoever calculated it (a refused merge then runs validations and counts under the global
graph lock, and replaces a calculation that the user requested); stop at the first refusal in the
checks too (the reviewer finds the second problem only after fixing the first one and running the
checks again); check the data conflicts before the refused steps (a branch with a refused step and
a conflict would then be refused with the text of the conflict, which changes what `BranchMerge`
returns today).

## R4. How each caller stores the result

**Finding**: the statements of `core/schema_change/queries/impact.py` match an impact through
`SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`, the edge to one staged schema change. A pre-merge result has
several steps, each of another schema change, and no such edge. `complete_impact` refuses anything
but one step.

**Decision**: add `core/schema_change/before_merge/repository.py::BeforeMergeResultRepository` with
its own statements in `core/schema_change/queries/before_merge.py`:

- `start(branch, at, user_id)`: in one statement, delete the `before_merge` impact of the branch
  with its steps, their records and its data validations, and create a `running` one. Returns the
  ID.
- `set_task(impact_id, task_id)`, `set_stage(impact_id, stage)`, `complete(impact_id, result)`,
  `fail(impact_id, error)`: each writes only to a `running` impact of that ID and returns whether
  it wrote, after the write lock of the vertex, as the staged statements do.
- `store_done(branch, result, user_id)`: in one statement, delete the `before_merge` impact of the
  branch and create a `done` one with its steps and records. A merge that its validations refuse
  uses it.
- `get(branch)`: the `before_merge` impact of the branch, or `None`.

Each step is linked to the impact (`SCHEMA_IMPACT_HAS_STEP`) and to the schema change that it read
(`SCHEMA_CHANGE_HAS_STEP`); each record gets its cause edges from the operations of that schema
change. A data-diff validation is linked to the impact by the new edge
`SCHEMA_IMPACT_HAS_VALIDATION` and has no cause edge.

The pipeline flow uses `start`, `set_stage`, `complete` and `fail`. The merge uses only
`store_done`, and only when its validations refuse it: it creates no `running` record, writes no
stage and takes no lock, so it never waits for a calculation and a calculation never stops it
(FR-009). An accepted merge and a merge refused before its validations write nothing to the
pre-merge result. An error of the count before `store_done`, or a database error of `store_done`,
is logged and does not replace the refusal, as `MergeSchemaGate._refuse` does for the application.
The merge then stores nothing, and the refusal states that the details could not be saved.

**Rationale**: a `running` record of the merge would need the lock of FR-019 to read as `RUNNING`,
and the merge must not wait for that lock.

**Alternatives considered**: extend the staged statements with an optional schema change (each
statement would hold two shapes and the lock order of the staged ones would no longer be stated in
one place); let the merge take the lock by force (`lock.py::InfrahubLock` has no such operation).

## R5. The lock, a calculation that waits for a worker, and a stopped worker

**Finding**: FR-019 sets a lock in the cache with a time to live of 60 seconds, renewed
`lock.py::LOCK_RENEWALS_PER_TTL` times per time to live (`registry.get(..., ttl=..., renew=True)`).
The request runs on one process, which creates the running record and submits a task; a task worker
takes the lock when it starts the task. Between the two, the record is `running` and no process can
hold the lock. `config.py` has the setting `main.merge_failure_grace_period_seconds` (default 180),
which `core/schema_change/staging/apply_state.py::StagedApplyStateReader` already uses to report an
apply as running for some time after it started.

**Decision** (agreed by the owner on 2026-12-17; FR-019 and FR-013 hold it):

- constants in `core/schema_change/constants.py`:
  `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_NAMESPACE = "schema-change-before-merge-result"`,
  `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_LOCK_TTL_SECONDS = 60`,
  `SCHEMA_CHANGE_IMPACT_STAGE_WAITING` ("Waiting for a worker to start the calculation"),
  `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_STOPPED_ERROR` (the text of a calculation that stopped),
  `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_NOT_STARTED_ERROR` (the text of a calculation that no worker
  started within the time of the setting);
- the request creates the running record with the waiting stage. The worker takes the lock, then
  writes the next stage. A worker that finds its record with the waiting stage after the time of
  the setting has passed since the request sets it to `failed` with the not-started error and
  stops;
- `core/schema_change/before_merge/state_reader.py::BeforeMergeCalculationStateReader.read`
  returns a state (running, stopped, not started, or the stored status); for a `running` record:
  - with the waiting stage: running until the time of the setting has passed since the request,
    then not started;
  - with any other stage: running while the lock of its branch is held, else stopped. The reader
    asks the lock (the injected lock registry's `get(...)`, then `InfrahubLock.locked()`), as `DiffCoordinator` does for a diff
    update that runs, so the same code reads a Redis lock and the lock of one process that a test
    without Redis uses;
- the reader takes the lock registry, the grace time and a clock in its constructor, and the time
  to live is an argument of the component that takes the lock, so a test waits for neither;
- the query returns a `running` record that is not running by this rule with the status `FAILED`
  and no `stage`: with the not-started error for a record with the waiting stage, and with the
  stopped error for any other. It reads the lock only for a `running` record that a worker
  started. The stored record is not changed by the read;
- the request starts nothing while the state is running, and returns the stored `task_id`;
- the description of the setting in `config.py` names this third use, and the generated
  configuration reference is regenerated;
- no status is added: `SchemaChangeImpactStatus` stays `RUNNING`, `DONE`, `FAILED`.

**Limit**: when no worker starts the task before the time of the setting has passed, the record
reads `FAILED`, and the calculation is lost even if a worker starts it later: that worker stores
the failure and stops, so a client that reads the query until the status is not `RUNNING` reads
one end state. The reviewer requests a new calculation. The cache supports Redis only
(`config.py::CacheDriver`).

**Alternatives considered**: a status `QUEUED` (changes the published values of an enumeration that
the staged impact shares); a separate grace time of 60 seconds for every running record (reports a
record whose worker has not started as failed after one minute, and cannot tell it from a stopped
worker); ask the task manager for the state of the stored task (one more service on a read of the
query); let the request write the lock key (a lock belongs to the process that took it).

## R6. The refusal for a staged schema change

**Finding**: `core/schema_change/staging/guard.py::StagedSchemaChangeGuard` refuses the merge in the
mutation and again in `core/branch/tasks.py::merge_branch`, before the gate. The two entry points
use two texts (`SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR`,
`SCHEMA_CHANGE_STAGED_PROPOSED_CHANGE_MERGE_REFUSED_ERROR`).

**Decision**: `BeforeMergeReader.read` reads the staged schema change of the branch
(`StagedSchemaChangeReader.get_staged_schema_change`) and adds one refusal with the text
`SCHEMA_CHANGE_STAGED_BRANCH_MERGE_REFUSED_ERROR`. The result stores the ID of the staged schema
change, or none (R8). In a merge the guard has already refused, so the read finds none.

**Rationale**: acceptance scenario 5 of User Story 1. The result belongs to the branch, so it uses
the text that names the branch.

## R7. The migrations of a step are counted on the nodes that the merge migrates

**Finding**: the parts of a scoped count exist.

- `core/migrations/schema/node_scope.py` defines `BranchDiffNodesScope` and `CreatedNodesScope`,
  `MigrationNodeScopeResolver.resolve` returns the node IDs of a scope, and
  `MigrationScopeSelector.scope_for` chooses, for each migration, those IDs or every node.
- `core/migrations/query/selection.py::MigrationSelectionQuery` renders one selection for the write
  and for the count, limited to `node_ids`; `core/migrations/shared.py::MigrationInput.node_ids`
  carries them.
- `core/merge/schema_step_applier.py::MergeSchemaStepApplier._run_steps` gives a
  `default_on_branch` step the scope of the branch's diff, and a `branch_on_default` step the
  nodes created on the default branch or the global branch after `branched_from` and before the
  merge timestamp.
- `staging/migration_counter.py::MigrationImpactCounter.count` builds its `MigrationInput` without
  `node_ids`, so it counts every node. This is the only missing link.

**Decision** (FR-020):

- `MigrationImpactCounter.count` takes the node IDs of each migration, or none for every node;
- the calculation resolves the two scopes once, with the time of the calculation in place of the
  merge timestamp, and applies `MigrationScopeSelector` to each migration. The code that builds the
  two scopes moves out of `_run_steps` into a method of `MigrationNodeScopeResolver`, which the
  merge and the calculation call;
- `SchemaChangeImpactBuilder` is split into `PlannedStepValidator` and
  `PlannedStepMigrationCounter`; the staged calculation calls both, and `BeforeMergeMigrationCounter`
  counts the steps of both directions on the second, with `kind_counts`;
- a migration whose count cannot equal what the merge migrates is stored without a count, with a
  reason. `MigrationCountDependencyDetector` gives the reason inside one schema change; the
  calculation also runs it across the earlier steps of the same direction.

**Not verified, and tested first**: the code was read and no test was run. Once the counter
exists, a check in the helper of the component merge tests
(`backend/tests/component/core/merge/helpers.py`) compares each count of the result calculated
just before the merge with `nbr_migrations_executed` of the applied migration record of the same
step, in the merge modules with migrations. Two cases are expected to need work:

- a `default_on_branch` step is counted on the branch, because a node that the branch created is
  not on the default branch before the merge. A node that existed before and that the branch
  changed can then look as if it needs the migration, although the default branch already migrated
  it. Example: main adds `asset_tag`; the branch creates 5 devices and changes 2 older ones; the
  merge migrates 5. If the test shows 7, the count restricts the scope to the nodes that the branch
  created, or reads the merge view, whichever the test confirms;
- a step whose migration selects nodes by a kind or a name that an earlier step writes counts
  before that write. The dependency detection across steps marks it as not counted. A new value of
  `SchemaChangeMigrationCountUnknownReason` is added only if the existing four do not name the
  case.

**Cost and decision**. The merge counts only after its validations refuse it, under the global graph
lock, so that the result it stores is complete (FR-009). An accepted merge counts nothing: its
merge application records the number of nodes that each migration changed. A write to either
branch between a check and a merge can change the count without setting `out_of_date`, so the
merge never reuses a count of the checks.

One local run of the largest merge benchmark used 10 schema changes and 1,000 nodes created on
the default branch. Each step counted 1,000 nodes. The timer in
`backend/tests/benchmark/intensive/merge_part_timer.py` measured 15.8318 seconds from the start
of the diff update through the data constraints, before the graph write. Counting took 0.3077
seconds (1.94% of that interval). Resolving the two scopes took another 0.1374 seconds (2.81%
combined). The measurement held the graph and diff locks. It excludes the separate read and
validation used to supply the counter and the write of the result. The run preceded the move to
the updated staged-view branch.

**Limit**: a node created or changed between the calculation and the merge is not counted, and a
data change does not mark the result out of date (FR-011).

**Alternatives considered**: list the migrations without a count (rejected by the owner on
2026-12-17: the reviewer should read the number before the merge); count on every node (a number
that the merge does not match); count in every merge (the merge decision does not use the counts,
and an accepted merge would count under the global graph lock for a result that its merge
application supersedes); store the result of a merge without counts (it would replace the counts
of the checks with none).

## R8. What the result stores to tell later that it is out of date

**Finding**: `models.py::SchemaChangeImpact.is_out_of_date` compares `schema_hash` and
`branched_from` of the branch. `resolutions_hash`, `branch_version` and `default_branch_version`
are stored fields; nothing compares them. `SchemaConflictResolutionReader.read` needs the schema of
the default branch at `branched_from`, loaded from the database, to keep only the conflicts on
schema vertices.

**Decision**: a `done` pre-merge result stores, and the read of `out_of_date` compares:

- `schema_hash`: the hash of the schema of the branch (a schema change on the branch);
- `default_branch_schema_hash` (new property): the hash of the schema of the default branch (a
  schema change on the default branch);
- `branched_from` (a rebase);
- `staged_schema_change_id` (new property): the ID of the staged schema change of the branch, or
  none (a staging, a discard, and an apply, which also changes the schema hash);
- `resolutions_hash`: a hash of the node ID, the field and the selected side of each conflict of
  the diff that is on a schema vertex.

`core/schema_change/before_merge/selection_hash.py::SchemaConflictSelectionReader` computes the hash
for the calculation and for the read. It keeps a conflict when its node ID is an element ID of the
schema that the registry holds for the branch or for the default branch
(`SchemaBranch.get_schema_element_ids`), so the read loads no schema from the database. A test
checks that it keeps every conflict that the plan reads through `SchemaConflictResolutionReader`.
`branch_version` and `default_branch_version` are stored from the plan and not compared.

`out_of_date` stays null for a result that is not `DONE`. One method
`SchemaChangeImpact.is_before_merge_out_of_date(...)` holds the comparison; the resolver reads the
two branches from the database (`build_stored_branch_reader`), the staged schema change ID and the
current hash.

**Rationale**: FR-011 lists four events; each maps to one stored value. Hashes hold after a merge
that was rolled back and gave the default branch the same version number again; version numbers do
not.

**Alternatives considered**: compare the two stored versions (see above); load the ancestor schema
on each read (a schema load from the database for every read of the query).

## R9. The stages and how a replaced calculation stops

**Finding**: `staging/calculator.py::_stage` names a stage only for the error text. FR-013 asks for
`stage` on the record as each stage starts.

**Decision**: stage texts as constants in `core/schema_change/constants.py`
(`SCHEMA_CHANGE_IMPACT_STAGE_*`): "Waiting for a worker to start the calculation", "Updating the diff of the branch", "Reading the branch and its
schema", "Checking the operations", "Planning the schema change", "Running the validations",
"Counting the migrations", "Storing the impact". `SchemaChangeImpact` gains `stage: str | None`,
which only a `running` impact holds; the statements that complete or fail an impact remove it.

- The statement that creates a running impact, staged or pre-merge, sets the waiting stage.
- The staged calculation writes its six stages through a new `set_impact_stage` of
  `StagedImpactStore` (one statement on a `running` impact): it writes "Running the validations"
  before `PlannedStepValidator.validate` and "Counting the migrations" before
  `PlannedStepMigrationCounter.count` (R7). A write that matches nothing does not stop it: its later
  writes already match only a `running` impact.
- The pre-merge calculation writes five stages: updating the diff, reading the branch and its
  schema (which covers the plan, as one call of `BeforeMergeReader`), running the validations,
  counting the migrations, storing the impact. `before_merge/runner.py::BeforeMergeCalculationRunner`
  writes each stage before the call it names.
  A `set_stage` that returns false means the record was replaced by a merge or by a later request:
  the runner stops and writes nothing more (FR-009).

A stage that raises sets the result to `failed` with a fixed text that names the stage
(`SCHEMA_CHANGE_BEFORE_MERGE_RESULT_*_ERROR`), and the exception goes to the log of the task, as for
the staged calculation.

## R10. The flow holds the diff lock only while it updates and reads the diff (agreed by the owner on 2026-12-17)

**Finding**: FR-005 asks for the diff update under the diff lock before the reads. FR-009 forbids a
calculation to delay the merge. `GraphMerger.merge` takes the diff lock of the branch, so it waits
for any holder.

**Decision**: the flow `core/schema_change/before_merge/tasks.py::calculate_before_merge_result`
builds `BeforeMergeCalculationRunner` and calls it. The runner updates the diff
(`DiffCoordinator.update_branch_diff`), takes the diff lock (`DiffLocker.acquire_lock`), calls
`BeforeMergeReader.read`, releases the diff lock, then calls the validator and the counter. The merge
calls the three components under the diff lock, as today.

`read` also resolves the node IDs of the two migration scopes (R7), so that the validations, the
counts and the store read nothing from the diff.

**Limit**: a merge that starts while the flow updates or reads the diff waits for that, not for the
validations or the counts. FR-009 and FR-005 state this. The result describes the diff at the time
of the reads; a diff update during the validations does not change it.

**Limit, worker stopped**: `DiffLocker` takes the diff lock with no time to live. When the worker of
the flow stops between `acquire_lock` and the end of `read`, the lock stays held until the scheduled
task `locks/tasks.py::clean_up_deadlocks` deletes it: its holder is not an active worker and the
lock is older than `cache.clean_up_deadlocks_interval_mins` (default 15 minutes). A merge of the
branch waits until then. The same holds today when the worker of a diff update of the pipeline
stops. For a merge whose own worker stopped, `core/merge/failure_recoverer.py` clears the diff
lock through `StaleLockCleaner`. This feature does not change the diff lock (FR-009).

## R11. The request, from GraphQL and from the pipeline (agreed by the owner on 2026-12-17)

**Finding**: the pipeline runs in a task worker. `run_proposed_change_pipeline` submits each of its
checks itself with `get_workflow().submit_workflow(...)` and uses the SDK client only to read; it
starts no check through a mutation. It returns before any other check when the branch is
synchronized with Git and a repository has a merge conflict. The mutation of the static contract checks the account, refuses the
default branch and returns `ok`, `started`, `task`. `graphql/middleware.py` refuses every mutation
while a merge runs unless it is in `ALLOWED_MUTATIONS_DURING_MERGE`.

**Decision**: `core/schema_change/before_merge/requester.py::BeforeMergeResultRequester.request`
holds the behaviour; the mutation and
`proposed_change/tasks.py::run_proposed_change_pipeline` both call it:

1. refuse the default branch (`ValidationError`) and a branch that does not exist;
2. when the branch is `MERGING`, return `started=False` and the ID of the running `branch-merge`
   task found by the branch tag, or no task;
3. when `BeforeMergeCalculationStateReader.read` returns running, return `started=False` and the
   stored `task_id`;
4. else `start` a running record, submit the workflow
   `SCHEMA_CHANGE_BEFORE_MERGE_RESULT_CALCULATE` with the branch tag, store the task ID with
   `set_task`, and return `started=True`. When the submission raises, set the record to `failed`
   with a "could not be started" text, as `StagedImpactCalculationSubmitter` does.

The mutation is added to `ALLOWED_MUTATIONS_DURING_MERGE`, so that item 2 can answer. The pipeline
calls the requester for `CheckType.ALL` and `CheckType.SCHEMA`, with no test on `has_data_changes`.

Two requests at the same moment can both pass item 3 and both reach item 4. The second `start`
deletes the record of the first; the flow of the first finds its record gone and stops (R9). A
request that passes item 2 just before a merge takes the branch can delete the result that the
merge stored, and its flow stores a result calculated on the merged branch; the merge application
keeps what the merge found.

**Rationale**: the pipeline gets the same behaviour without a GraphQL call to its own server and
without an SDK method, which is out of scope.

## R12. Reading the result in GraphQL

**Decision**:

- the query resolver reads `BeforeMergeResultRepository.get` for the branch of the request, applies
  R5, and builds the node with the existing `build_schema_change_impact_node`;
- `steps` uses the existing `SchemaChangeImpactStepsDataLoader`;
- `data_validations(limit, offset)` is a page of `InfrahubSchemaChangeValidation`, served by a new
  loader and a new page query on `SCHEMA_IMPACT_HAS_VALIDATION`, as `final_validations` of an
  application is served by `SchemaChangeApplicationValidationPageQuery`. It is empty for a staged
  impact;
- `merge_application` resolves `MergeApplicationRepository.get_latest_merge_application` for the
  branch of the impact, only for the type `BEFORE_MERGE`;
- `target_version` of a step: stored on the step of a pre-merge result at the calculation (the
  version of the default branch at the calculation plus the rank of the step among the
  `branch_on_default` steps that apply an operation); for an applied `BRANCH_ON_DEFAULT` step of a
  merge, the version of the copy that the step is linked to; null otherwise;
- the failing nodes of a pre-merge validation are read on the branch, then on the default branch
  for a node that the branch does not hold (a node created on the default branch after
  `branched_from`), and the viewer needs the view permission on both:
  `FailingNodeScope(branch=<branch>, permission_branches=(<default>, <branch>),
  fallback_branches=(<default>,))`. Acceptance scenarios 1 and 3 of User Story 1 verify it.

## R13. Removing the Schema Integrity check and deprecating its two kinds

**Finding**: the check lives in `proposed_change/tasks.py`
(`run_proposed_change_schema_integrity_check`, `_record_schema_integrity_failure`,
`_clear_schema_integrity_failure`, `_get_proposed_change_schema_integrity_constraints`), the model
`RequestProposedChangeSchemaIntegrity`, the workflow `REQUEST_PROPOSED_CHANGE_SCHEMA_INTEGRITY`,
and the kinds in `core/schema/definitions/core/propose_change_validator.py`. The front end names the
kinds in four files (`get-check-details-from-api.ts`, `check.ts`, `check.tsx`, `menu.ts`) and has a
component `schema-integrity-conflicts.tsx`; `tests/e2e/proposed-changes/test_proposed_changes_checks.py`
waits for the text "Schema Integrity". The SDK submodule lists both kinds in
`python_sdk/infrahub_sdk/protocols.py`.

**Decision**:

- remove the flow, the model, the workflow definition and the helpers; for a merge of a proposed
  change that raises `MergeConstraintsViolatedError`, return `Failed` with the message of the error
  and record nothing;
- remove `MergeSchemaAnalyzer.get_candidate_schema_for_check` and
  `ObjectConflictValidatorRecorder.clear_failure` when no other caller is left (to check with a
  search in the task);
- keep the two kinds in the core schema definitions and in `core/constants/infrahubkind.py` for
  this release. Describe each as deprecated and name `InfrahubSchemaChangeBeforeMergeResult`. A
  node kind has no deprecation field, so the description holds the notice. Regenerate
  `core/protocols.py`, `schema/schema.graphql` and the front-end types;
- graph migration `m087_delete_schema_validators` and `GRAPH_VERSION = 87` delete, in batches,
  every vertex with the label
  `CoreSchemaValidator` or `CoreSchemaCheck` with its attribute and relationship vertices. Both
  kinds are branch-agnostic, so their nodes are on the global branch only. The migration does not
  touch the stored schema. `core/schema/definitions/deprecated.py` does not mark the kinds absent
  in this release;
- front end: remove the fragment on `CoreSchemaCheck`, the two map and menu entries and the
  component, because no node of these kinds exists after the upgrade. No new view is added
  (IFC-3745);
- end-to-end test: remove the wait for "Schema Integrity";
- `utilities/proposed_change_faker.py`: remove the two kinds;
- the SDK keeps the two protocols, and the submodule stays on the pin from before this feature. A
  module that `infrahubctl protocols` generates for a user schema imports every built-in protocol
  of the SDK (`infrahub_sdk/protocols_generator/header.j2`), so a module that a user committed
  stops importing when the SDK drops a protocol. The kinds are removed after a release of the SDK
  in which `infrahubctl protocols` imports only the protocols that the generated module references,
  and after users had time to regenerate their modules.

**Kept kinds verified on 2026-12-18.** Restoring the two definitions in memory produced the same SDK
protocols as the pin from before this feature. Removing the two absence markers as well made
`test_baseline_holds_the_processed_core_schema` pass unchanged.

**Later removal verified on 2026-12-17.** A temporary component test loaded the old core schema and
created a proposed change, a failing schema validator and its check in a fresh Neo4j container.
After omitting the two definitions from `core_models` and running the upgrade's
`infrahub/cli/db.py::update_core_schema`, `SchemaManager.load_schema_from_db` still returned both
kinds. With both nodes marked `HashableModelState.ABSENT` in `deprecated_models`, the same update
removed exactly those two kinds from the stored schema. The next `check_core_schema_diff`
reported `UP_TO_DATE`. A second test upgraded the graph from version 86 to 87 and then applied
the core schema update. The database held neither kind nor any nodes of them, and
`verify_graph` passed.

**Checks pipeline scope** (`dev/guidelines/checks-pipeline.md`): the artifact, generator,
repository and user validators keep their `CoreValidator` and `CoreCheck` records and their
events. The data validator keeps `CoreDataValidator` and `ObjectConflictValidatorRecorder`. Only
the schema validator moves off the shared records, because its result is one record per branch with
no history and a permission filter that a `CoreCheck` cannot apply. The merge of a proposed change
still refuses any validator, other than the data validator, that has not succeeded.

## R14. Tests

**Decision**, following `dev/guidelines/backend/testing.md` and the memory notes of this project
(narrow runs, component tests before functional ones, no test for an absent call):

- unit, with recording and failing doubles of the protocols and an injected clock:
  `SchemaChangeImpact` rules for `stage` and the out-of-date comparison; the record builder; the
  reader, the step validator and the migration counter (step statuses, refusals with no node ID,
  no data-diff validation without a final schema, the counted steps); the merge gate (order of
  refusals, a failing store); the state reader; the runner (order of the calls and the diff lock,
  a replaced record, the grace time, a failed stage); the requester;
- component (database or Redis), each module in one class with class-scoped data and records
  written through the repository: `BeforeMergeResultRepository` statements (one result per
  branch, a write to a replaced record returns false, data validations deleted with the branch);
  the lock of a calculation taken through one lock registry and read through another on the same
  Redis, with no wait; the selection hash against `SchemaConflictResolutionReader`; the out-of-date
  reader over the four events in order; the graph migration; the query and the mutation through
  GraphQL (anonymous refused, default branch refused, `hidden_count`, a refusal with no node ID);
  the acceptance scenarios of User Story 1 and the final-check case of User Story 2 beside the
  merge tests in `backend/tests/component/core/merge/`; SC-001 and the count comparison as a check
  in `merge_with_the_components_of_a_merge` of those tests, with the excluded cases named;
- no integration Docker test: see Complexity Tracking in the plan;
- functional: one test of the independent test of User Story 1 through the API (the pipeline stores
  the result, and the merge of the proposed change is refused the same way);
- removed: `test_schema_integrity_*` under `functional/proposed_change` and
  `integration/proposed_change`, and the Schema Integrity cases of the other test files of the
  search in R13, each replaced by a pre-merge case where it covers a behaviour that remains.

## R15. Documentation and changelog

**Decision**: update `dev/knowledge/backend/schema-change-merge.md` (section "The before-merge
result"), `merge-schema-checks.md` (remove the Schema Integrity limits and the last section),
`schema-change-staging.md` (`stage`), `telemetry.md` (`CoreSchemaValidator` key gone),
`branch-status.md` and `schema-load.md` where they name the check; the user docs
`docs/docs/proposed-changes/overview.mdx`, `branches/merge.mdx`, `branches/resolve-conflicts.mdx`,
`branches/parallel-branches.mdx` and `learn/tutorials/review-and-merge-a-change.mdx`; regenerate
the reference docs. Two changelog fragments: `removed` (the Schema Integrity check) and `added` (the
pre-merge result, query and mutation). The `removed` fragment states that the kinds
`CoreSchemaValidator` and `CoreSchemaCheck` are deprecated, return no node after the upgrade and
are removed in a later release, and that the upgrade deletes the Schema Integrity validators of
every proposed change, merged and closed ones included. `proposed-changes/overview.mdx` states the same, and that a client that waits for the
checks of a proposed change reads the query `InfrahubSchemaChangeBeforeMergeResult` until `status`
is not `RUNNING` (FR-003). IFC-3745 is released together with this feature and documents the views
of the Checks tab; the user docs of this feature describe the query.

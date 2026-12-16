# Research: stage a schema change, view its impact, then apply or discard it

**Date**: 2026-12-11 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

Each section states a decision, the reason for it, and the alternatives that were rejected. Code
locations are given as `module::symbol`, relative to `backend/infrahub/` unless the path says
otherwise. Every location was read on the commit `3b27b2e7d3` and checked again on the commit `01464e0240` of
`ifc-3621-stage-schemas`.

## R1. What exists today, and what this feature adds

The records and components of the IFC-3623 work exist. Nothing writes an impact yet:

- `core/schema_change/models.py::SchemaChangeImpact` is read by
  `record_serializer.py::impact_from_properties` and deleted with its branch by
  `queries/branch_deletion.py::SchemaChangeDeleteByBranchQuery`. No query creates it.
- No query writes the edges `SCHEMA_IMPACT_HAS_STEP`, `SCHEMA_STEP_HAS_VALIDATION` or
  `SCHEMA_OPERATION_CAUSED_VALIDATION`. They are only read or deleted.
- `SchemaChangeImpactType` holds only `before_merge`. `SchemaChangeStatus.STAGED` and
  `SchemaChangeMigrationStatus.PLANNED` exist, and no code sets them.
- `MergeApplicationRepository` holds `create_final_validation_records`, which writes validation
  records under an application, with no edge from an operation. It has no writer of validation
  records under a step.
- `core/schema_change/replay/validation_runner.py::StepValidationRunner.run` validates a candidate
  schema against a branch's data and stores nothing.
- `core/migrations/query/selection.py::MigrationSelectionQuery.count_changes` counts, for each
  kind, the nodes that the write of a migration query would change, without running the write.
  Only tests call it.

This feature adds the writers, the calculation, the staged schema change's lifecycle, the reads
and the refusals. Project N
([IFC-3714](https://opsmill.atlassian.net/browse/IFC-3714)) later adds the `before_merge`
calculation on top of the same writers (spec FR-005).

## R2. A staged schema change is a schema change record with the status `staged`

**Decision**: staging stores a `SchemaChange` with the status `staged`, no version, and its
operations, through a new query in `core/schema_change/repository.py`. It creates no application
and no step. In the same statement, it deletes the branch's earlier staged schema change with its
operations and its impact, and creates the new impact with the status `running` (R5). Staging
again therefore gives the staged change a new ID, which the staged schema view needs (spec FR-018).

**Reason**: the schema change record already holds operations, a summary, a source and an author,
and `InfrahubSchemaChange(status: [STAGED])` already selects by status
(`history_reader.py::SchemaChangeListQuery`). The planner, the copies of a merge, the name update
of a rebase and the version resolver read only `applied` schema changes (IFC-3623 research, R28),
so a staged change changes nothing in a merge or a rebase.

**Alternative rejected**: a separate `StagedSchemaChange` record. Every reader of operations, the
branch deletion and the history query would then handle a second record type.

**Statuses of a staged schema change**:

| Status | Set when |
| --- | --- |
| `staged` | staging stores it; it keeps this status while an apply runs, and after a refused or failed apply |
| `applied` | the apply succeeds; it then gets its version and parent, as a load does |

A discard, a replacement and the deletion of the branch delete the record. No staged change ever
gets the status `failed`, because a failed apply keeps it staged (spec FR-012).

**An apply in progress** is the staged change with a step under an application of type `apply`
and status `running` (R9), while the apply lock of the branch is held by an active worker (R19).
The status `running` of the schema change itself cannot mark it: a schema load's own schema change
is `running` with no version while the load runs (`queries/load.py::SchemaChangeCreateQuery`), so a
check on `running` would also find every load in progress.
`SchemaChangeRepository.get_staged_schema_change(branch)` returns the staged change and whether a
`running` apply application of it exists, in one query from the index on `SchemaChange(branch)`.
`StagedApplyGate` then reads the stored status of the branch and, through `StagedApplyLockReader`,
the holder of the apply lock, to tell an apply that runs from an apply that stopped (R19).

## R3. Staging through `POST /api/schema/stage`

**Decision**: a new endpoint `api/schema.py::stage_schema`, next to `load_schema`. It takes the
same body as a load (`SchemaLoadAPI`) and the `branch` query parameter. In order:

1. The branch status check of a load (`_refuse_blocked_branch`, which calls
   `BranchStatusChecker.check`).
2. The permissions of a load: `MANAGE_SCHEMA` through `define_global_permission_from_branch`, and
   `EDIT_DEFAULT_BRANCH` on the default branch (spec FR-014).
3. The per-file validations of a load (`validate_reserved_names`, the warnings), then the read of
   the fields that the files set to null, as a load reads them
   (`core/schema/cleared_fields.py::SchemaFieldClearsReader.read` on the `payload` of each file).
4. A refusal when an apply of the branch's staged change runs, so staging does not wait behind an
   apply that holds the schema lock, or when an apply stopped (spec FR-001, R19).
5. Under `lock.registry.global_schema_lock()`: the branch is read again with its status check and
   the refusal of step 4; the candidate is built with `build_candidate_from_submitted_schemas`, as
   a load builds it, with the `clears` of step 3. The warnings of the candidate
   (`SchemaCandidate.warnings`) are added to the warnings of the response, as a load adds them.
6. When the candidate's diff is empty, the endpoint returns with no schema change and no task, and
   the staged change already on the branch stays with its impact (spec FR-003). This is the test of
   a load: `if not result.diff.all`. When the diff is not empty and the candidate has no operation,
   the request is refused with `SchemaChangeWithoutOperationError` (422), whose message says that
   this is an error in Infrahub to report, and nothing is staged (owner, branch 2 review 2.2).
7. Otherwise one statement stores the staged change and a `running` impact (R2), still under the
   lock.
8. After the lock is released, the endpoint sends `SchemaChangeStagedEvent` (R20), then submits the
   calculation workflow (R5) and returns the schema change ID, the task ID, the diff and the
   warnings. The event is about the store, so it is sent before the submission and also when the
   submission raises. When the submission raises, it sets
   the impact to `failed` with `SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR`, by the match of
   R5 step 6, and the endpoint answers `202` with the schema change ID and `task_id` null, because
   the impact reports the failure (owner, branch 2 review 2.3). When the write of the failure also
   raises, the impact stays `running` and would report neither a task nor an error, so the endpoint
   raises `StagedImpactNotSubmittedError`; the schema change stays staged. Steps 5 to 8 run in
   `core/schema_change/staging/stager.py::SchemaChangeStager`, which the route resolves with
   `Depends()` (owner, branch 2 review 2.1).
   `core/schema_change/staging/calculation_submitter.py::StagedImpactCalculationSubmitter.submit`
   does the submission and the write of the failure for the endpoint and for the recalculation. It
   returns the task, or logs the error of the submission and raises `StagedImpactNotSubmittedError`
   from it, with what became of the impact: `failed`, no longer `running` because another request
   replaced or discarded it, or still `running` because the write of the failure raised too.
   The recalculation mutation replaces the impact and submits through
   `StagedImpactCalculationSubmitter.recalculate`, and lets that error propagate. A cancelled
   request does not stop the submission (`cancellation.py::finish_despite_cancellation`), so the
   impact has a task or is `failed` before the cancellation is raised. The staging request runs the
   lock, the read, the store, the event and the submission in one such call, and the mutation runs
   the replacement and the submission in one, so a cancellation after a write still submits.

The candidate is not validated here: the calculation runs the validations and stores them.

**Reason for the schema lock**: the operations are built against the branch's current schema. A
load that runs between the build and the write would make the stored operations describe a schema
that no longer exists. The lock is held for the candidate build and one write, which a load does
too before its validations.

**Alternative rejected**: a GraphQL mutation for staging. A schema file is sent to the REST load
today, and the SDK and `infrahubctl` send it there; the spec places the endpoint next to it.

## R4. What the impact of a staged change holds, and where each part is stored

**Decision**: the impact is a `SchemaChangeImpact` with `impact_type = staged`, with one step of
direction `direct` linked to the staged change, and under it the planned migration records and the
validation records with their failing nodes. New fields (see [data-model.md](data-model.md)):

| Spec item (FR-004) | Stored as |
| --- | --- |
| The schema diff | not stored: the response of the staging returns it (owner, 2026-12-15) |
| The planned migrations, with counts per kind | migration records with the status `planned` under the step, each with `kind_counts` (R7) |
| Every constraint checked, and the failing nodes | validation records under the step, as IFC-3623 defined them |
| The calculation status, its time, its error | `status`, `calculated_at` and `error` on the impact |
| The invalid operations | `invalid_operations` on the impact (R8) |
| The error of a schema the operations produce but that is not valid | `schema_error` on the impact (R8) |

`out_of_date` is not stored (R10). The impact also stores `schema_hash` and `branched_from` at the
calculation, so that `out_of_date` can be read. `resolutions_hash` holds the hash of no resolution,
`refusals` is empty, and `branch_version` and `default_branch_version` are not set: a `staged`
impact reads none of them.

**Link from the impact to its staged change**: a new edge type
`SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`, from the impact to the schema change. The spec allows it "if the
link from a step to its schema change is not enough". It is not enough: a `running` impact has no
step yet, and the field `impact` of a schema change must find a running impact too.

**Alternative rejected**: the property `schema_change_id` on the impact. Records link to each other
with edges elsewhere (a step to its schema change), and `DETACH DELETE` of either record then
removes the link with no second statement.

## R5. The calculation workflow, its lock, and how a replaced change stores nothing

**Decision**: a Prefect flow `schema-change-staged-impact-calculate` in
`core/schema_change/staging/tasks.py`, with a `WorkflowDefinition` in `workflows/catalogue.py`
(added to `WORKFLOWS`). Its parameters are the branch name, the impact ID and the
`InfrahubContext` that every submitted flow receives (`dev/guidelines/backend/prefect-payloads.md`). The flow
resolves the database and the lock registry at its top, builds `StagedImpactCalculator` through a
factory and returns nothing.

`StagedImpactCalculator.calculate`:

1. Takes the lock `lock.registry.get(name=<branch>, namespace="schema-change-staged-impact",
   ttl=SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS, renew=True)`, so one calculation runs on a
   branch at a time (spec FR-005), and the lock is renewed while the calculation runs.
2. Reads the staged schema change of the branch. When the branch holds none, it stops: the change
   was discarded or applied (spec FR-010). Otherwise it stores the ID of its own task run on the
   impact as `task_id`, by the match of step 6 (`StagedImpactStore.set_impact_task_id`); when that
   match writes nothing, because the impact is not stored, is no longer running or is no longer
   linked to its staged schema change, it stops. It does not read the impact by its ID. The caller
   passes the task ID to `calculate`: the flow passes the ID of its flow run, and an apply that
   calculates inline passes the apply's task ID.
3. Reads, at one time that becomes `calculated_at`, the branch with its `branched_from`, and the
   schema of the branch and of the default branch through `BranchSchemaReader` (below), with their
   hashes, so that `branched_from` and the hash come from one read of the branch. The impact stores
   the hash of the branch schema it used.
4. Checks the operations (R8). When one is invalid, or the schema they produce is not valid, it
   completes the impact with the invalid operations or the schema error, no step and no diff.
5. Plans one step (R6) and builds the impact (R7).
6. Completes the impact in one statement that matches the impact by its ID and the staged change
   through `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`. When either is gone, the statement writes nothing.
7. On an `Exception` in steps 1 to 6, it logs the exception with Prefect's run logger, so the
   Tasks page of the web interface shows it in the task's log (`graphql/queries/task.py:46-73`,
   `dev/knowledge/backend/async-tasks.md:291`), and sets the impact to `failed` by the same match.
   The impact's `error` is a fixed text that names the stage that failed: taking the lock of the
   branch, reading the branch and its schema, planning, the operation
   check, the validations, the migration counts, or storing the impact (owner, 2026-12-12). The
   exception's text is not stored on the impact, because it can hold database details
   (constitution VI), as the design document decided for the merge. A failed apply keeps the
   error of a load (`core/schema_change/application_runner.py:62-66`, spec FR-012), because its
   migration errors hold text the schema owner needs.
   The read of step 2 and the task ID write belong to the stage of reading the branch and its
   schema; the `fail_impact` of a refused step and `complete_impact` belong to the stage of storing
   the impact; a planned step with no refusal and no candidate fails the planning stage; any other
   error of the build after its validations fails the stage of the migration counts. When
   `fail_impact` itself raises, `calculate` raises that error and the impact stays `running`; a
   recalculation replaces it. A cancellation of the calculation sets a `running` impact to `failed`
   with `SCHEMA_CHANGE_STAGED_IMPACT_CANCELLED_ERROR`, a write that the cancellation does not stop,
   then raises the cancellation.

**`BranchSchemaReader`** (owner, 2026-12-12): a worker's registry follows the stored schema
through the broadcast `RefreshRegistryBranches` that `SchemaUpdatedEvent` sends
(`events/schema_action.py:84-87`). A broadcast that fails is dropped
(`dev/knowledge/backend/message-bus.md`, "Broadcast Messages"), so a worker can keep an older
schema until the recurring refresh (`tasks/recurring.py`). The impact would then describe that
older schema while storing the current hash, and `out_of_date` would read false.
`core/schema_change/staging/branch_schema_reader.py::BranchSchemaReader.read(branch_name)` reads
the stored branch and its `schema_hash`, compares it with the registry's hash, refreshes the branch
from the database when they differ, and returns the stored branch and a copy of the schema
(`SchemaBranch.duplicate`) with the hash of that schema, because a later refresh changes the
registry's schema in place. The refresh runs
under `local_schema_lock()` and calls `tasks/registry.py::reload_branch_registry`, the steps that
`update_branch_registry` runs for a new hash: it loads the schema, replaces the cached branch and
builds the GraphQL schema, so no reader pairs the new schema with the older cached hash. The calculation (step 3), the apply (R9) and the staged schema view (R14)
read the schema through it. The staging request and the check of `data_changed` (R10) call its
`refresh_registry`, which runs the same check and reload and returns the registry's schema without
a copy. `wait_for_schema_to_converge` (`workflows/utils.py:73-104`) was
rejected: it waits until every worker reports the same hash, also when this worker is current, and
the staged schema view would keep a check of its own.

Staging again, a recalculation, a discard and an apply each delete the impact before their own
work, so a calculation that still runs for a deleted impact matches nothing at step 6 and stores
nothing. The lock is not what makes FR-010 hold; the delete is.

**Recalculation**: the mutation `SchemaChangeStagedImpactCalculate` (spec FR-010) replaces the
impact with a new `running` one in one statement, then submits the same workflow, and returns the
task ID. A submission that raises sets the impact to `failed`, as staging does (R3, step 8).

**An impact left `running`** (owner, 2026-12-12): when the worker of a calculation stops, the impact
stays `running`. A recalculation replaces it, because a recalculation is refused only for an apply
that runs or stopped. The calculation renews its lock while it runs, so the time to live
`SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS` only releases the lock of a worker that stopped
(owner, branch 2 review 1.1). The description of `status` says that an impact `running` for longer
than that time can still be running, and that an impact whose calculation stopped before it could
store its result (its worker stopped, or the impact could not be set to `failed`) is also left
`running`; a staging whose impact cannot be set to `failed` answers `500`. Writing the
`running` impact inside the workflow instead was rejected: it would not cover a worker that stops,
a queued calculation would look like none, and a queued workflow of a replaced change would need a
check of its own before it creates an impact. It is refused when the branch has no staged change, while an apply of it runs, and when
an apply of it stopped (R19).

**Reason for a `running` record at staging**: the spec lists `running` among the statuses
(FR-004), so a client reading the staged change right after staging must find an impact that says
so.

**Alternative rejected**: storing the impact only when the calculation ends, as the IFC-3623 design
planned for `before_merge`. A client could not tell a calculation that runs from one that never
started.

## R6. Planning the staged change with `plan_direction`

**Decision**: the calculator calls `replay/planner.py::SchemaReplayPlanner.plan_direction` with
the direction `direct`, the branch's registry schema as `base_schema` and as `target_schema`, no
`target_changes`, the staged change as the one `changes` entry (a `StoredSchemaChange`), and an
empty `SchemaConflictResolutions`. This is the call that IFC-3623 research R28 describes, and
`tests/unit/core/schema_change/replay/test_planner.py` already tests it on the default branch's
schema.

The planned step holds the candidate built by `SchemaCandidateBuilder.from_operations` with the
stored positions, so its migrations and constraints carry their causes. A refused step (an
operation the schema cannot take, which R8 has already caught in most cases) completes the impact
as `failed` with the refusal text.

**Alternative rejected**: calling `from_operations` directly. The spec requires the impact builder
to take planned steps (FR-005), so that project N passes its own planned steps to the same builder.

## R7. The impact builder and the counts of each planned migration

**Decision**: `core/schema_change/staging/impact_builder.py::SchemaChangeImpactBuilder.build` takes
the planned steps, the branch whose data is read, `is_isolated` and the impact type, and returns an
unstored impact value (`BuiltImpact`) with its steps, planned migrations and validation outcomes.
For each step it:

- runs `StepValidationRunner.run` with `skip=step.replaced_constraints` and `is_isolated=True`, the
  branch view that a schema load validates in (`dev/knowledge/backend/merge-schema-checks.md`);
- counts each migration of the candidate with `MigrationImpactCounter` (below);
- gives the step the status `passes` when every validation passed, and `would_fail` otherwise.

It reads no diff and no default branch data. The status `conflict` is not used (spec FR-009).

**Counting a migration without running it**: every migration query is a `MigrationSelectionQuery`
with a `render_selection()` that the write and `count_changes` share. A new method on
`core/migrations/shared.py::SchemaMigration`, `count_changes(migration_input, branch)`, builds the
queries that `execute` would run and returns, for each kind, the number of nodes changed and the
number of values deleted. To keep the count and the write from drifting apart, the migrations that
override `execute` (`AttributeKindUpdateMigration`, `AttributeSupportsGeneratedSchemaMigration`,
`NodeAttributeAddMigration`, `NodeKindUpdateMigration`, `NodeRelationshipRemoveMigration`,
`NodeUniquenessConstraintsUpdateMigration`) move the choice of which queries run, with which
parameters, into one method that both `execute` and `count_changes` call. That choice holds the
early returns, for example "the attribute's profile support did not change".

- **Nodes changed**: `count_changes` of each query. When two queries of one migration select nodes
  of the same kind (`NodeRemoveMigrationQueryIn` and `...Out` select the same nodes), the node
  count of the kind is the highest of them, not their sum.
- **Values deleted**: a new class variable `deleted_item` on `MigrationSelectionQuery` names the
  variable of the selection whose distinct count is the number of values deleted, or `None`. It is
  set on `NodeRemoveMigrationQueryOut` (nodes), on `AttributeRemoveQuery` and its profile and
  template subclasses (attributes), and on `NodeRelationshipRemoveMigrationQuery` (the
  `Relationship` vertices, one for each peer). The count query returns both numbers. The deleted
  count of a kind is the sum of the deleted counts of the queries that select it, because no two
  queries of one migration delete the same item: `NodeUniquenessConstraintsUpdateMigration` builds
  one `ProfilesAttributeRemoveMigrationQuery` for each attribute, so a constraint on two
  attributes of a kind with 3 profiles deletes 6 values; of the two queries of
  `NodeRemoveMigration`, only the outbound one sets `deleted_item`; the profile query and the
  template query of `AttributeSupportsGeneratedSchemaMigration` select different kinds.

`MigrationImpactCounter` builds each migration as `TaskSchemaPathMigrator.migrate` and
`schema_path_migrate` build it (the previous node schema, the derived schema pairs, the new schema
branch), and runs the counts of the migrations at the same time, each in its own read-only session,
at most `SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY` at once (`.agents/rules/python-database-queries.md`).
The construction is moved out of `schema_path_migrate` into a function that both call, so they
build the same migration.

**A migration lists only the kinds whose nodes it would change** (owner, 2026-12-12). The migration
of `attribute.unique.update` is `AttributeSupportsGeneratedSchemaMigration`, whose queries select
only profile and template nodes (`core/migrations/schema/attribute_supports_generated_schema.py`).
Making `serial` unique on `DcimDevice` therefore lists `ProfileDcimDevice` and `TemplateDcimDevice`,
and no `DcimDevice` entry: the constraint `attribute.unique.update` checks the devices and changes
none. The example of spec FR-004 was corrected to this.

**Alternatives rejected**:

- An entry for every kind that the migration's `get_changed_kinds` names, with 0 for a kind it does
  not select. The zeros would add entries that the apply never writes.
- An entry for the kind of the migration's schema path with its node count, as the first example of
  FR-004 showed. That count would not be the number of nodes changed, which SC-002 compares with
  the apply.

**Alternative rejected**: separate count queries written for the impact. They would drift from the
writes; `count_changes` exists so that the count and the write render the same selection.

### Migrations that are not counted

**Decision** (owner, 2026-12-14): a migration that selects nodes by what a migration of an earlier
phase of the same schema change writes is not counted. Its record stores no count and a reason
(`kind_counts_unknown_reason`), GraphQL returns `kind_counts` as null with
`kind_counts_unknown_reason`, and the other migrations keep their counts.

`SchemaMigration.count_changes` counts each migration on the graph as it is before any write. A
schema change can hold several migrations, which the apply runs in the order of their phases
(`core/migrations/schema/phases.py`). A migration of a later phase can select nodes by a kind or a
name that exists only after a migration of an earlier phase has run. Example: a schema change
renames `TestCar` to `TestAuto` and removes `color`; the removal query builds its kinds from the new
schema (`TestAuto`), which no node has before the rename. A component test run on 2026-12-12
confirmed a kind rename followed by an attribute removal, and an attribute rename followed by an
attribute kind update.

`staging/migration_dependency.py::MigrationCountDependencyDetector` decides from the migrations of
the candidate (each names its schema path, which holds the kind and the field after the change) and
the schemas before and after it. The detection reads the migrations rather than the operations,
because each of the four earlier changes gives a migration, the phase order belongs to the
migrations, and a migration path already names the kind after every rename. A migration M is not
counted when a migration E of an earlier phase:

| E | M | Reason |
| --- | --- | --- |
| `node.name.update` or `node.namespace.update` on kind K | any migration on K, or on a generic that K inherits from before or after the rename (it selects its profiles and templates from `used_by` of the new schema) | `kind_renamed` |
| `attribute.name.update` on attribute A of K, whose previous name is P | a migration on A of K; a migration on P of K, such as the addition of a new attribute P, whose count reads the graph before the rename; or a migration on K as a whole (a schema path of type `node`, such as the uniqueness constraints update) | `attribute_renamed` |
| `node.inherit_from.update` on K | a migration on a generic that K gains or loses | `inheritance_changed` |
| `node.remove` on K | a migration on K or on a generic that K inherits from, or a relationship removal whose peer is K or one of those generics | `kind_removed` |

Within the phase of the kind updates, which run one after another, a kind update of K that the
scheduler runs after another kind update of K (`core/migrations/schema/scheduler.py::migration_sort_key`)
is not counted either, with the reason of the earlier one (for example a rename of K and a change of
its `inherit_from` in the same change: the rename is marked `inheritance_changed`).

Within the phase of the node removals, a removal that the scheduler runs after the removal of K is
not counted, with the reason `kind_removed`, when it removes a generic that K inherits from or, when
K is a generic, a kind that uses K. Both removals select the nodes of the kind, by its label or by
the label of its generic, so the later one would count again the nodes that the earlier one deletes.

The kind removal rule covers every later migration on the generic, not only a field removal: each
selects the nodes of the generic, which include the nodes that the removal deletes. A migration that
is alone on its kind and its field is counted. Unit tests of the detector cover each case and an
independent migration (`tests/unit/core/schema_change/staging/test_migration_dependency.py`); a
component test checks the stored records of a kind rename plus an attribute removal
(`test_impact_calculation.py::TestStagedKindRenameImpact`).

A later change will count a migration that follows a rename under the names before the change,
instead of marking it as not known.

## R8. Invalid operations

**Decision**: `core/schema_change/staging/operation_checker.py::StagedOperationChecker.check`
compares each stored operation with the branch's current schema, in memory:

- `ELEMENT_REMOVED`: the kind, attribute or relationship that the operation changes or removes is
  not in the schema; for `node_add` and `element_add`, the kind that receives the element is not
  in the schema; for `node_property` and `element_property`, the target has no property at the path
  that the operation sets, for example a parameter of the previous kind of an attribute whose kind
  the branch changed. The current value is null.
- `VALUE_CHANGED`: for `node_property` and `element_property`, the current value of the property
  differs from the operation's `previous_value`; for `node_rename`, the current name differs. The
  current value is the JSON of the current value.
- `ELEMENT_EXISTS` (owner, 2026-12-12): for `node_add`, the kind is in the schema; for
  `element_add`, the attribute or relationship is in the kind; for `node_rename`, the new name is
  in the schema. These are the cases where the applier raises `SchemaOperationTargetExistsError`
  (`core/schema_change/applier.py:70-73`, `:116-120`, `:185`, `:206-208`). The current value is
  the JSON of the element's definition on the branch.

An operation that the earlier operations of the same change make valid (an attribute that the
change itself adds, then changes) is checked against the schema after those operations, so the
checker applies each operation before checking the next one. The checker catches
`SchemaOperationTargetNotFoundError` and `SchemaOperationTargetExistsError` and turns each into its
reason, so the applier's errors never reach the caller as exceptions.

**`schema_error`** (owner, 2026-12-12): when every operation fits, the checker processes the result
once, as `SchemaChangeApplier.apply` does after the last operation. Processing each intermediate
schema would report a state the change passes through, for example a relationship added before the
kind it points to. A `ValueError` of that processing is the case where each operation fits but the
schema they produce is not valid, for example a relationship to a kind that a forced load removed.
Its text is stored in `schema_error` on the impact, as a load turns it into a `SchemaNotValidError`
(`api/schema.py:233-234`). The checker returns `StagedOperationCheck`: the problems and the schema
error. Processing raises `SchemaNotFoundError`, which is not a `ValueError`, for a
relationship to a kind that the schema does not have, and `infrahub.exceptions.ValidationError`,
which is not one either, for the number pool and scoped pool checks and for a kind that changes
between node and generic; the checker stores the `message` of each, which is the text a load shows
for it.

When the list is not empty or `schema_error` is set, the impact is completed with them, and no
step, migration or validation is calculated. Apply is refused (spec FR-009), and
`GET /api/schema?staged=true` is refused with 422 and the reasons or the error (spec FR-018). A
recalculation that finds every operation valid and the schema valid empties the list and clears
`schema_error`.

**Alternatives rejected for the schema error**:

- A reason `SCHEMA_INVALID` in `invalid_operations` with no position: the entry belongs to no
  operation, and `position` would become nullable for every entry.
- A `failed` calculation with the text as its `error`: a client could not tell a calculation that
  broke from a change that can no longer be applied, and every recalculation would fail the same
  way.

**Reason**: the applier never compares `previous_value` (`core/schema_change/applier.py`), so a
`VALUE_CHANGED` operation would be applied over the new value without an error. Calculating
migrations and validations for a change that cannot be applied would show counts for a schema that
will not exist.

**A rebase does not update the names in a staged change**: a rebase updates the names in the
applied schema changes of the branch (`core/schema_change/rebase_updater.py`). A staged change
that names a kind or field that the default branch renamed reads `out_of_date` after the rebase,
and its recalculation reports `ELEMENT_REMOVED`. IFC-3623 research R28 left this to D1; this choice
needs no change to the rebase.

## R9. Applying a staged change

**Decision**: the mutation `SchemaChangeStagedApply` submits the flow
`schema-change-staged-apply` with the branch and the ID of the staged change, and returns the task
ID. The flow builds `StagedSchemaChangeApplier` and calls its one method. Before the locks, it
refuses a branch with no staged change, a staged change other than the one the mutation named
(it was replaced after the request), and an apply that runs or stopped (R19). It then takes the
calculation lock of the branch (R5), the apply lock of the branch (R19), then
`global_schema_lock()`, and holds the three until the apply ends. The calculation lock comes first
because a calculation holds it and then waits for the local schema lock, so an apply that held the
schema lock and waited for the calculation lock would never end:

1. It reads the stored branch and refuses a branch still `APPLYING`, which under the apply lock is
   one that an earlier apply left, and a branch in `APPLY_FAILED` (R19). It runs
   `BranchStatusChecker.check`, and refreshes the registry with the branch's stored schema through
   `BranchSchemaReader.refresh_registry` (R5), which makes no copy, under the schema lock, so no load
   changes it before the apply ends.
2. It reads the staged change again; none, or a staged change other than the one named, is a
   refusal, and so is a `running` application, which under the apply lock is one that an earlier
   apply left (R19). `staging/apply_admission.py::StagedApplyAdmission` holds the checks before the
   locks and the checks of steps 1 and 2.
3. In one statement, it creates an application with the new type `apply` and the status
   `running`, with the branch's `schema_changed_at` before the apply, and one `direct` step with
   the status `running` and the apply's start timestamp, linked to the schema change
   (`SCHEMA_CHANGE_HAS_STEP`). The schema change stays `staged`; this application marks the apply
   in progress (R2). The application and step are those of a load, so the history query
   lists them under the schema change's `steps`.
4. It replaces the impact with a new `running` one and calls `StagedImpactCalculator.calculate`
   for it inline, which enters the calculation lock that the apply holds. A calculation
   flow still queued for the earlier impact then finds it deleted and stores nothing, and a new
   recalculation request is refused while the apply runs (R5).
5. When the staged change is invalid (R8) or a validation did not pass, it sets the application to
   `refused` with a text that names the failing validations and their counts, as
   `core/merge/schema_gate.py::build_refusal_text` does, and sets the step to `not_reached`. The
   schema change stays `staged`.
6. Otherwise it takes a second timestamp, after the calculation, and writes it as the `at` of the
   step in a statement that commits before the update; the application keeps the start of the
   apply. A node created on the branch during the calculation is then older than the update, so
   the migrations change it, and the recovery of R19 rolls back the writes at the timestamp of the
   step. When the application is no longer `running`, the statement writes nothing and the apply
   fails without an update. It resolves the next version (`SchemaChangeVersionResolver.resolve_next`)
   under the schema lock, then runs `SchemaUpdateCoordinator.execute` at the second timestamp with
   the planned candidate, the step ID and `WorkflowMigrations`, as `SchemaChangeApplicationRunner.run`
   does for a load, with a final step that marks the schema change, the step and the application
   `applied` with that version and `applied_at` set to the second timestamp, and deletes the impact.
7. When the coordinator raises, it has already rolled back the schema and the data
   (`_handle_failure_and_rollback`). The applier sets the application and step to `failed` with
   the error and closes the migration records as `SchemaChangeMarkFailedQuery` does. The schema
   change stays `staged`, and the impact recalculated at step 4 stays.
8. After success it refreshes the registry and the worker's schema hash as
   `schema/load_applier.py::SchemaLoadApplier` does, then sends `SchemaChangeAppliedEvent`, then
   `SchemaUpdatedEvent` as its child (R20).

The apply takes the calculation lock with the same time to live and renewal as a calculation (R5),
because the lock registry refuses one lock asked for with two settings
(`core/schema_change/staging/apply_locks.py::StagedApplyLocks`). The lock is renewed while the
apply runs, so on Redis the apply keeps it however long it runs. A calculation submitted before the
apply waits until the apply ends, then stores nothing because the apply replaced its impact.

The update is shielded from cancellation as `SchemaChangeApplicationRunner` shields a load, so a
cancelled apply ends `applied` or rolled back. A worker that stops is not covered by the shield or
by the coordinator's rollback, which runs only on an `Exception`
(`core/schema/update_coordinator.py:163-225`); R19 recovers it.

**Reason for the coordinator, not `SchemaReplayStepRunner`**: the spec requires a full rollback on
failure (FR-012). The step runner never rolls back and requires a node scope; the coordinator
validates nothing itself but rolls back the schema and the data at the load's timestamp.

**Alternative rejected**: calling `SchemaChangeApplicationRunner.run`. It creates a new schema
change through `SchemaChangeRecorder.start`; the apply must keep the staged change's ID and
operations. The applier writes its records with the queries of the repository, through the protocol
`StagedApplyStore`, and takes the version from `SchemaChangeVersionResolver`.

## R10. `out_of_date` and the data changes since the calculation

**Decision**:

- `out_of_date` (spec FR-007) is calculated when it is read: true when the branch's current
  `schema_hash.main` or `branched_from` differs from the value stored on the impact. It is null
  for a `running` or `failed` impact. A schema load, a dropdown or enum mutation, a Git repository
  sync, a merge into the branch, a rebase and the forced rebase of an upgrade all change one of
  them. A data change does not.
- `data_changed` (spec FR-008, owner decision of 2026-12-14) is a boolean calculated when it is
  read, by `core/schema_change/staging/data_change_checker.py::StagedDataChangeChecker` and
  `DataChangedQuery`. It is true when a node with, as a label, a kind that a migration record or a
  validation record of the impact names (a node carries the labels of the generics it inherits
  from, `core/schema/node_schema.py::get_labels`) has an edge on the impact's branch or on the
  global branch that started after `calculated_at`. The edges read are `IS_PART_OF`,
  `HAS_ATTRIBUTE` and `IS_RELATED` of the node, and `HAS_VALUE`, `IS_PROTECTED`, `HAS_SOURCE` and
  `HAS_OWNER` of its attributes and relationships. An `IS_RELATED`, `HAS_SOURCE` or `HAS_OWNER`
  edge whose `to` is after `calculated_at` also counts, because removing a relationship on the
  default branch, and clearing the source or the owner of an attribute or a relationship (on the
  default branch, or on a branch that wrote the edge), only set `to`
  (`core/query/attribute.py::AttributeClearNodePropertyQuery`,
  `core/query/relationship.py::RelationshipUpdatePropertyQuery`). The component test
  `test_edges_of_a_change.py` runs the checker after each kind of change, on a branch and on the
  default branch. It is null for a `running` or `failed` impact. On a user branch, changes on the
  default branch are not read (spec FR-008). A kind that the schema of the branch does not hold is
  left out.
- **The shape of the query** (owner decision of 2026-12-14, after review): the query starts from
  the range indexes on `from` of each edge type, and on `to` of the three types above, each with
  its own `MATCH` and `USING INDEX SEEK`, ordered by the indexed time. It keeps the edges of the
  branch and of `-global-` in a filter of its own, maps each edge to its node, keeps a node that
  has one of the kinds as a label predicate in the pattern (`n:A|B`), and stops at the first match.
  The earlier start from the label index of the kinds was dropped for two defects: on a kind with
  more nodes than its node limit, the label index (ordered by internal ID) gives a node created
  after the calculation last, so the check was almost always null (30,000 `InfraInterface` on
  `main` and one interface created on the branch gave null); and the bound did not limit the
  edges expanded from each node, which a kind with many peers makes large.
- **The limit of the check**: the indexes hold the edges of every branch, and no index holds
  `branch` and `from` together, so the read is in proportion to what every branch wrote after the
  calculation. The query reads at most `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT = 200_000`
  edges; when none of them changed a node of the kinds and more edges changed, `data_changed` is
  null, which the field description states. To tell, the query reads the edges again, up to one
  more than the limit, without mapping them. `SCHEMA_CHANGE_STAGED_DATA_CHANGE_NODE_LIMIT` is
  removed. The value 200,000 comes from the profile of R16, "Measurements": with no match, the
  query costs about 2.2 µs for each edge on that machine (both reads; 1.1 s for 500,000 edges),
  and the checker took 0.535 s at the limit of 200,000. No time budget was set for the read.

No existing query does this. `kind_node_change_repository.py::KindNodeChangesQuery` matches the
`kind` property, not labels, reads one branch and requires the node to exist on the default branch
at `branched_from`; `core/query/diff.py::DiffCountChanges` has no kind filter.

**Reason for a calculation when read**: the facts change after the calculation, and a stored value
would itself need a freshness rule.

## R11. Refusing a merge, a schema load and the dropdown and enum mutations

**Decision**: `core/schema_change/staging/guard.py::StagedSchemaChangeGuard` reads whether the
branch has a staged change with `SchemaChangeRepository.get_staged_schema_change` (R2), and raises
`StagedSchemaChangeRefusedError` (a `ValidationError`). A merge of a branch with a staged change is
always refused: no merge path takes `force`, and the user applies or discards the change before
merging (owner, 2026-12-15). `refuse_branch_merge` and `refuse_proposed_change_merge` refuse a
merge, and `refuse_merge` calls one of them, depending on whether the merge has a proposed change;
`refuse_schema_change` refuses a schema load and the dropdown and enum mutations, and the caller
calls it only when `force` is false. The guard is called:

- in `graphql/mutations/branch.py::BranchMerge.mutate`, with `refuse_branch_merge`, before the
  workflow is submitted;
- in `graphql/mutations/proposed_change.py::ProposedChangeMerge.mutate`, with
  `refuse_proposed_change_merge`, before the proposed change is set to merging (`:479-481`);
- in `graphql/mutations/proposed_change.py::InfrahubProposedChangeMutation.mutate_update`, with
  `refuse_proposed_change_merge`, when the update sets the state to `merged`, next to the refusals
  of a draft proposed change and of a branch that needs an upgrade (`:179-196`), before the state
  is set to merging (`:198-201`). This is the update `CoreProposedChangeUpdate` that the merge
  button of the web interface sends
  (`frontend/app/src/entities/proposed-changes/ui/action-button/pc-merge-button.tsx:24`);
- in the merge flow `core/branch/tasks.py::merge_branch`, with `refuse_merge`, under the global
  merge lock, after the check that the branch is `OPEN` and before the merge sets `MERGING` or the
  write protection, and again in `core/merge/orchestrator.py::BranchMergeOrchestrator`, under the
  global graph lock, before the merge writes anything. A merge of a proposed change gets the text of
  `ProposedChangeMerge`, and another merge the text of `BranchMerge`. `BranchMerge` reaches it
  through `merge_branch_mutation` and `BRANCH_MERGE`; `ProposedChangeMerge` and the update reach
  it through `PROPOSED_CHANGE_MERGE` (`proposed_change/tasks.py::merge_proposed_change`). The
  proposed change flow returns the refusal as its failure and sets the proposed change back to
  `open`, as for its other refusals;
- in `api/schema.py::load_schema`, with `refuse_schema_change` and a new query parameter
  `force: bool = False`, under the schema lock, after the early return of a load whose diff is
  empty and before the validation, the migrations and any write, so a load that changes nothing is
  accepted;
- in `graphql/mutations/schema.py::apply_attribute_property_change`, with `refuse_schema_change`
  and a new argument `force: Boolean` on `SchemaDropdownAdd`, `SchemaDropdownRemove`,
  `SchemaEnumAdd` and `SchemaEnumRemove`, under the schema lock.

`force` needs no permission other than that of the action. A forced load or mutation leaves the
staged change staged. A merge into the branch, a rebase and an upgrade call no guard (spec
FR-017).

**Every merge path calls the same guard** (owner, 2026-12-12): a branch is merged through
`BranchMerge`, `ProposedChangeMerge` and the update of a proposed change to `merged`. The three
paths share no merge check today: `BranchMerge` checks the branch status and calls the merge
mutation hook (`graphql/mutations/branch.py:390-402`), the update refuses a draft and a branch that
needs an upgrade, and `ProposedChangeMerge` checks only that the proposed change is open. Each path
calls the one `StagedSchemaChangeGuard`, built by its factory, before it writes `merging` or starts
the merge, so a refusal leaves the proposed change `open` and returns in the response to the
request. The existing checks of each path are not moved into the guard, because that would change
what the existing paths accept. `CoreProposedChangeUpsert` with an ID does not run the merge
(`graphql/mutations/main.py:440-457` calls the generic update, not the proposed change's), so it
calls no guard.

**The merge flow checks again** (owner, 2026-12-14): the mutation reads the staged change once,
outside any lock, so a staging accepted while the merge waits in the queue
(`BranchMerge(wait_until_completion: false)`, or any merge whose flow starts later) would let the
merge run. The mutation keeps its check for the immediate refusal, which leaves
the proposed change `open` and returns in the response; the flow checks again, under the global
merge lock and before it writes anything, for a staging accepted in between. Its refusal leaves the
branch `OPEN` and reaches a caller that waits for the merge as the error of the request.

**A load that changes nothing is accepted** (owner, 2026-12-14): the load checks after the early
return of an empty diff, so a load equal to the schema of the branch returns the unchanged hash
while a change is staged.

**Alternatives rejected**:

- The guard in the merge flow `core/branch/tasks.py::merge_branch` only, which every merge path
  reaches. Its refusal reaches the client only through the task when `wait_until_completion` is
  false, so the mutations keep their own check, and the flow checks again.
- The guard on `BranchMerge` only, as the spec first listed, or on the two merge mutations only, as
  this plan first listed. The merge button of the web interface would merge a branch with a staged
  change and no refusal.
- A `force` argument on `BranchMerge`, `CoreProposedChangeMerge` and the merge flow, which would
  merge the branch and leave the change staged. A merged branch accepts no change, so the staged
  change could be neither applied nor discarded until the branch is deleted (owner, 2026-12-15).
- A `force` argument on `CoreProposedChangeUpdate` and `CoreProposedChangeUpsert`. These mutations
  are generated for every kind.

**Git repository sync** (spec FR-016): `git/integrator.py::import_schema_files` passes `force=True`
to the SDK's `schema.load`. The SDK gets the argument in a separate pull request on
`opsmill/infrahub-sdk-python` (`python_sdk/infrahub_sdk/schema/__init__.py::InfrahubSchema.load` and
`InfrahubSchemaSync.load`), sent as the query parameter `force=true`. The same pull request adds
`--force` to `infrahubctl schema load` (`python_sdk/infrahub_sdk/ctl/schema.py::load`), which passes
it to `schema.load` (owner, 2026-12-12). The submodule pointer moves here after that pull request
merges.

**The refusal messages** (owner, 2026-12-12 and 2026-12-15): each refusal of the guard names the
branch only:

- a schema load and the dropdown and enum mutations: "A schema change is staged on branch
  '<branch>'. Apply it with SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard,
  or retry with force set to true.", whose force sentence holds for the query parameter and the
  GraphQL argument;
- `BranchMerge` and the merge flow of a merge with no proposed change: "A schema change is staged
  on branch '<branch>'. Apply it with SchemaChangeStagedApply or discard it with
  SchemaChangeStagedDiscard before you merge the branch.";
- `ProposedChangeMerge`, the update of a proposed change to `merged`, and the merge flow of a
  proposed change: "A schema change is staged on branch '<branch>'. Apply it with
  SchemaChangeStagedApply or discard it with SchemaChangeStagedDiscard before you merge the
  proposed change."

No refusal gives the ID, author or time of the staged change, because the user who is refused may
not have the permission to view the staged change, which needs an authenticated account (R13). The
docs guide explains how to find the staged change, how to force a load or a dropdown or enum
mutation, and that a merge waits until the change is applied or discarded.

## R12. Discarding, permissions and the branch status rules of the new mutations

**Decision**:

- `SchemaChangeStagedDiscard` deletes the staged change, its operations and its impact in one
  statement. The statement matches the staged change only when no `apply` application of it is
  `running`, so a discard during an apply, or after an apply stopped, deletes nothing and is
  refused (R19).
- Stage, recalculate, apply and discard check `MANAGE_SCHEMA` through
  `define_global_permission_from_branch`, as `graphql/mutations/schema.py::_validate_schema_permission`
  does. On the default branch, `DefaultBranchPermissionChecker` already requires
  `EDIT_DEFAULT_BRANCH` for every mutation that is not exempt, and the REST stage endpoint checks
  it as a load does. No new permission and no new checker class.
- Apply runs `BranchStatusChecker.check` (spec FR-013). Recalculate runs no check of its own: the
  GraphQL middleware (`graphql/middleware.py::_gate_top_level_mutation`) already runs the same three
  checks, with the same errors, and refuses a mutation on a branch that needs a rebase, that is
  merged or that is merging.
- Discard must be allowed in every status except merged and during an apply (spec FR-011), so
  `SchemaChangeStagedDiscard` is added to `ALLOWED_MUTATIONS_ON_NEED_REBASE_BRANCH` and to
  `ALLOWED_MUTATIONS_DURING_MERGE`. It is not added to `ALLOWED_MUTATIONS_ON_MERGED_BRANCH`.

**Correction to the spec's governance list**: the spec says "new checks and registrations in the
GraphQL permission checkers". The checks are in the mutations and the middleware lists; no
permission checker needs a registration, because no mapping from mutation names to permissions
exists (`graphql/auth/query_permission_checker/`) and the schema mutations check inside `mutate`.

## R13. The staged change in the `InfrahubSchemaChange` query

**Decision**: the query is unchanged (spec FR-006). The type `InfrahubSchemaChangeNode` gets:

- `impact: InfrahubSchemaChangeImpact`, read through a new loader from the schema change ID along
  `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`; null when the change has no impact;
- `expected_version: Int`, `SchemaChangeVersionResolver.resolve_next(branch=...)` for a staged
  change, read with no lock because nothing is written; null otherwise. The branch is read from
  the database, as `out_of_date` reads it, because the version of a branch with no applied schema
  change depends on `branched_from`.

The type `InfrahubSchemaChangeImpact` returns its fields and `steps`, which reads
`SCHEMA_IMPACT_HAS_STEP` (a new page query, because `SchemaChangeStepPageQuery` reads only steps of
applications). A step's `migrations`, `validations` and `failing_nodes` reuse the existing types and
loaders. `InfrahubSchemaChangeStep.validations` gets the argument `constraint_name: String`, which a
new filter in `SchemaChangeStepValidationPageQuery` and its count apply.

Because the step type is reused, `InfrahubSchemaChangeStep.application` becomes nullable (a step of
an impact has no application), and the GraphQL enumeration `SchemaChangeStepStatus` gains `PASSES`
and `WOULD_FAIL`. `data_changed` reads the kinds of the impact's records through
`SchemaChangeHistoryReader.list_impact_record_kinds`, in
`staging/impact_data_change_reader.py::StagedImpactDataChangeReader`. A record names a kind as the
staged change leaves it, and the nodes keep their current label until the apply, so a kind that a
`node_rename` operation of the staged change renames is read under its name before the rename.

**Failing nodes of a staged impact**: the scope is `FailingNodeScope(branch=<impact branch>,
permission_branches=(<impact branch>,))`, so a node is read on the branch the validation read, and
the viewer needs the view permission there.

**Access**: `InfrahubSchemaChange` is already in `QUERIES_REQUIRING_AUTHENTICATION`.

## R14. The staged schema view: `staged=true` on three GET endpoints

**Decision**: `get_schema`, `get_schema_summary` and `get_schema_by_kind` take `staged: bool = False`.
When true, they ask `StagedSchemaProvider.get(branch)` for the schema, then build the response as
they do from the registry schema.

`StagedSchemaProvider`:

1. Reads, in one query, the branch's stored `schema_hash`, the default branch's stored
   `schema_hash` and the ID of the branch's staged change. With no staged change, it refuses with
   HTTP 404 and a message.
2. Returns the cached schema when the cache entry of the branch holds the same two hashes and ID.
   The default branch's hash is part of the check because processing reads the default branch's
   schema (`validate_attribute_parameters` resolves a number pool through it,
   `core/schema/schema_branch.py`).
3. Otherwise reads the operations, then the schemas of the branch and of the default branch through
   `BranchSchemaReader.read` (R5), which pull request 4 changes to take the branch and to copy with
   `SchemaBranch.duplicate_with_own_cache`. It refreshes the branch from the database when the
   registry holds another hash and copies the schema under the schema lock, with no await between
   the read and the copy. A registry refresh (`SchemaManager.load_schema` with
   `load_schema_from_db(schema=current_schema)`) changes the registry's `SchemaBranch` in place, so
   a copy made after a later await could be half loaded. The copy must not share the registry's
   node cache either: `SchemaManager.purge_inactive_branches` deletes from that cache every node
   hash that no branch of the registry uses (`core/schema/manager.py`), and a staged schema is not
   one.
4. Runs `StagedOperationChecker`, built with `SchemaChangeApplier(processor=SavedSchemaProcessor())`,
   which checks the operations and processes the result once; an invalid operation or a schema error
   refuses with HTTP 422 and the reasons or the error (R8), and the earlier cache entry stays. Each
   message ends with the next step: stage the file again against the current schema of the branch,
   or discard the staged schema change.
5. Stores the schema that the check returns as the branch's one cache entry, after
   `SchemaBranch.purge_unused_cache_entries` deletes from the copy's node cache every node that none
   of its kinds uses; otherwise each entry would keep the node cache of every branch.
   `SavedSchemaProcessor` (`core/schema_change/schema_processor.py`) first deletes every kind marked
   absent, the stored ones included (`SchemaBranch.process_nodes_state(include_stored=True)`).
   Processing alone keeps a removed kind that has an ID, because the apply saves the schema from its
   diff, which deletes the kind (`SchemaManager.update_schema_to_db`); so the view equals the schema
   read after the apply, with two exceptions. A kind, attribute or relationship that the change adds
   has no ID (`id` is `null`) until the apply stores it, and `id` is part of the hash of a kind
   (`BaseNodeSchema._exclude_from_hash` leaves out only `attributes` and `relationships`), so the
   hash of an added kind, the hash of a kind that gains an attribute or relationship, and the branch's
   `main` hash differ from those after the apply. On a branch other than the default branch,
   `GET /api/schema/{schema_kind}` for a removed kind returns 422 with `staged=true`, while after the
   apply the call without `staged` returns the default branch's definition of the kind when the
   default branch has it, because `SchemaManager.get` reads a kind that the branch lacks from the
   default branch. A removed attribute or relationship needs nothing more: the applier takes it
   out of its kind. Because the check of the view processes with the same processor, a node that
   still inherits from a removed generic is a schema error of the view (422). The calculation of the
   impact keeps its checker with `SchemaBranchProcessor`, which keeps that kind, so the impact and
   the apply accept such a change (a separate gap, not addressed here).

**No limit on the number of entries** (owner, 2026-12-12): each worker keeps one entry per branch
whose staged change was read, until the broadcast below or the per-request check removes it. The
registry keeps the schema of every active branch with no limit either (`core/schema/manager.py:56`),
and an entry costs mainly the nodes the change touches.

The cache is a process-global, built on first use by `get_staged_schema_cache` in its own registry
module (`core/schema_change/staging/staged_schema_cache_registry.py`), separate from
`StagedSchemaCache` (`staged_schema_cache.py`), as `dev/guidelines/backend/component-design.md`
requires.

**Clearing the cache in every process** (owner, 2026-12-12): a new broadcast message
`RefreshRegistryStagedSchema` (`message_bus/messages/refresh_registry_staged_schema.py`, routing
key `refresh.registry.staged_schema`) carries the branch name. Its handler
(`message_bus/operations/refresh/registry.py`) drops the branch's cache entry. The routing key
falls under `refresh.registry.*`, which every API server and task worker already binds
(`services/adapters/message_bus/__init__.py:62`, `rabbitmq.py:172-173`, `redis.py:888`), so no
new binding is needed. It is sent as an event sends its messages
(`services/adapters/event/__init__.py:36`):

- by the events of staging, of a discard and of a successful apply (research R20), in their
  `get_messages`;
- by `BranchDeletedEvent.get_messages`, next to `RefreshRegistryBranches`
  (`events/branch_action.py:36-46`).

The process that sends the event drops its own entry before, because a handler skips a message of
its own process (`initiator_id`). A broadcast that fails is dropped and not retried
(`dev/knowledge/backend/message-bus.md`, "Broadcast Messages"), so the check of the hashes and the ID
in step 2 stays: a lost message leaves an entry in memory, but never serves it.

Alternatives rejected:

- Dropping entries in the registry refresh (`tasks/registry.py::refresh_branches`): a discard
  changes no schema and starts no refresh, so its entry would wait for the recurring refresh.
- The message without the check of the hashes and the ID: a lost message would serve a discarded or
  replaced schema until the process restarts. The endpoints keep their access rule:
anonymous sessions are accepted when anonymous read access is on (`api/dependencies.py::get_current_user`).

## R15. Tests

| Tier | What it proves |
| --- | --- |
| Unit (`tests/unit/core/schema_change/staging/`) | `StagedOperationChecker` for each reason, for an operation made valid by an earlier one, and for a schema error when each operation fits; `SchemaChangeImpactBuilder` with the default branch, one `direct` step, doubles of the validation runner and the counter, and no diff read (spec FR-005); the step statuses; the refusal text of an apply |
| Unit (`tests/unit/core/schema_change/staging/`, `tests/unit/core/schema/`) | `StagedSchemaProvider` with doubles of its readers and the real checker: the cached entry, a build again after a replaced change or a changed default branch hash, two processes, the refusals that keep the earlier entry, and an entry that keeps only the node schemas of its kinds; a copy with its own cache still reads every kind after the original cache is purged |
| Component (`tests/component/core/schema_change/`) | `BranchSchemaReader` refreshes a branch whose registry hash differs from the stored hash, and only then; the staging, impact, apply and discard queries of the repositories; the deletion of a branch with a staged change and its impact (spec FR-019); `StagedDataChangeChecker` for a change on the branch, on the global branch, an inheriting kind, a kind the schema does not hold, a change on main for a user branch, a relationship removed on main, and the node limit; the edges that each change writes |
| Component (`tests/component/core/migrations/schema/`) | `count_changes` of each migration equals what its write changes, extending `selection_dataset.py::assert_count_matches_write` with the deleted counts |
| Component (`tests/component/graphql/`) | the three mutations: permissions, branch statuses, refusals; the `impact` and `expected_version` fields; pages and the constraint filter; failing nodes for two viewers; anonymous refusal; the three merge paths refused with no `force` argument; `force` on the dropdown and enum mutations; each refused merge of a proposed change leaves it `open` |
| Functional (`tests/functional/schema_change/`) | the acceptance scenarios of the three user stories through the REST and GraphQL APIs, with the flows run in process; SC-002 (the apply changes the counts the impact lists); a recalculation replaced during its run (FR-010) |
| Component (`tests/component/git/`) | a Git sync with `force` loads the schema of a branch with a staged change, which stays staged, and its impact reads `out_of_date` (FR-016) |
| Component (`tests/component/core/schema_change/`) | the recovery of a stopped apply (R19): a `running` apply application with no live lock holder is rolled back at its timestamp, the branch's schema metadata is restored, the application and step are `failed`, the change stays `staged`; a second run changes nothing; a `running` migration record refuses without `--force` |
| Benchmark (`tests/benchmark/intensive/`) | SC-001 and SC-003 |
| Manual, on a local stack | a worker stopped during an apply, then `infrahub recover apply` (quickstart, section 8) |

No end-to-end test: the feature has no user interface (spec, "Out of scope"), and `tests/e2e/`
holds browser tests.

No Integration Docker test (owner, 2026-12-12). CI runs `backend/tests/integration_docker/` on
every backend pull request at the top of a stack (`.github/workflows/ci.yml:549-558`, `:866`), and
these tests take long. The stopped apply is tested by hand on a local stack. A later Integration
Docker test must be kept out of the CI shards, which is a CI change that needs approval.

## R16. Benchmarks

- **SC-001**: `tests/benchmark/intensive/test_staged_schema_impact.py`. It reports times with no
  threshold (owner, 2026-12-12): the calculation, by part, and the check. With the `models/base/`
  kinds loaded and nodes created by the benchmark at two node counts, it times the calculation flow
  of a schema file on this branch and `POST /api/schema/check` of the same file on the commit before
  this work. The first commit of this branch serves as the commit before. It also times a read of
  `data_changed` for an impact calculated before writes of another branch on a kind that the
  impact does not name (100,000 and 400,000 edges), after a write of the branch of the impact, and
  after another branch wrote more edges than `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT`.
- **SC-003**: `tests/benchmark/intensive/test_staged_schema_reads.py`. It times `GET /api/schema`
  with and without `staged=true`, first and repeated calls from the same worker, on the core models
  alone, on the core models plus `models/base/` and the `models/examples/` extensions that load
  over it (contract and peering manager), and on the large generated schema below, without its
  nodes: the view reads no data. Each case empties the graph with `delete_graph` after it.
- **The large generated schema** (owner, 2026-12-12): the design document asks D1 to measure "on
  a schema of customer size", and no customer schema is used. A helper in
  `tests/benchmark/intensive/` generates a schema of the core models plus
  `STAGED_BENCHMARK_GENERATED_KIND_COUNT` node kinds, each with
  `STAGED_BENCHMARK_ATTRIBUTE_COUNT` attributes and `STAGED_BENCHMARK_RELATIONSHIP_COUNT`
  relationships to other generated kinds, and creates `STAGED_BENCHMARK_NODES_PER_KIND` nodes of
  each kind. The kind count starts at 1,000, about ten times the 101 kinds of the internal and core
  schema that the design document measured; the counts are constants of the benchmark, so a later
  measurement can change them. SC-003 and SC-001 both use it; the staged change of each benchmark
  changes an attribute of one generated kind and adds an attribute to another.

Both run only with the `ci/run-intensive-benchmarks` label (`tests/benchmark/README.md`). The pull
request reports the numbers.

### Measurements

Measured on 2026-12-13, on a machine with 8 CPUs (AMD EPYC 9R45) and 30 GB of memory, with Neo4j
2026.10.1 enterprise started by testcontainers and the workflows run in the test process.

- The calculation and `POST /api/schema/stage`: the working tree on commit `ee27576ea0` of
  `ifc-3621-stage-schemas-2-staging`, with the benchmark files. Command, from the repository root:
  `INFRAHUB_LOG_LEVEL=CRITICAL uv run pytest -v backend/tests/benchmark/intensive/test_staged_schema_impact.py --dist=no --codspeed`
  (5 passed in 506.75 s).
- The read of `data_changed`: measured on 2026-12-14 on the same machine, on the working tree on
  commit `5a828bf6c4` of the same branch with the change of `data_changed`. The two query shapes
  were profiled with `PROFILE` in a component test that is not committed, on the generated schema
  of the benchmark (4 kinds of 20 attributes and 1 relationship, 10 nodes of each kind on `main`),
  after `refresh_planner_statistics`. The benchmark cases ran with
  `uv run pytest "tests/benchmark/intensive/test_staged_schema_impact.py::TestBenchmarkStagedDataChangedRead" "tests/benchmark/intensive/test_staged_schema_impact.py::TestBenchmarkStagedDataChangedReadAtTheNodeLimit" -s`
  from `backend/` (4 passed in 162.51 s).
- `POST /api/schema/check` before this work: commit `01464e0240` (the commit of `develop` that
  this feature starts from), in a temporary git worktree, with the same generator, the same files
  and the same node counts, run with the virtual environment of this branch. `pyproject.toml`,
  `uv.lock` and the `python_sdk` pointer are the same on both commits.
- pytest-codspeed runs each case twice. The table gives the second run. The first run of a
  calculation was 0.17 to 0.26 s slower. The first check was up to 0.08 s slower on `models/base`;
  on the generated schema the two checks differed by 0.04 s on this branch and by 0.23 s on
  `01464e0240`, where the first one took 9.145 s.

Times in seconds. The staged file changes the maximum length of one attribute and adds one
attribute with a default value.

| Part | `models/base`, 1,000 nodes of `OrganizationManufacturer` | `models/base`, 10,000 nodes of `OrganizationManufacturer` | Generated schema of 1,000 kinds, 10 nodes of each kind |
| --- | --- | --- | --- |
| `POST /api/schema/check` on `01464e0240` | 0.861 | 0.932 | 9.370 |
| `POST /api/schema/check` on this branch | 0.871 | 0.959 | 9.117 |
| `POST /api/schema/stage`, without the calculation | 0.624 | 0.635 | 6.970 |
| Whole calculation | 0.935 | 1.050 | 8.014 |
| Read of the staged change | 0.005 | 0.004 | 0.023 |
| Read of the branch and its schema | 0.003 | 0.002 | 0.005 |
| Operation check | 0.295 | 0.298 | 2.948 |
| Planning | 0.293 | 0.299 | 2.960 |
| Validations | 0.268 | 0.332 | 2.002 |
| Migration counts | 0.010 | 0.044 | 0.003 |
| Writing of the impact | 0.005 | 0.005 | 0.006 |
| Other, not split | 0.056 | 0.066 | 0.067 |

The generated schema has 5 attributes and 2 relationships for each kind. Its setup took 116.4 s for
`POST /api/schema/load` and 90.5 s to create the 10,000 nodes.

Profile of the two shapes of the query of `data_changed` that were compared first. The worst case: another branch wrote
439,989 edges (6,567 nodes of 67 edges) after the calculation, on a kind that the impact does not
name, and the branch of the impact changed nothing. "Kinds of the other branch's writes": the same
data, read for the kind that the other branch wrote. The common case: the branch of the impact then
changed one attribute of a node of a kind the impact names. Rows and database hits are summed over
the operators of the plan; seconds are the median of 5 runs.

| Case | Shape | Result | Rows | Database hits | Seconds |
| --- | --- | --- | --- | --- | --- |
| Worst case | From the `from` index of each edge type | false | 440,022 | 879,986 | 0.136 |
| Worst case | From the labels of the kinds | false | 1,884 | 3,622 | 0.002 |
| Kinds of the other branch's writes | From the `from` index of each edge type | false | 440,022 | 1,182,068 | 0.165 |
| Kinds of the other branch's writes | From the labels of the kinds | false | 618,242 | 1,630,427 | 0.146 |
| Common case | From the `from` index of each edge type | true | 295,547 | 591,040 | 0.091 |
| Common case | From the labels of the kinds | true | 1,833 | 3,513 | 0.001 |

The shape kept then, from the labels with the limit of 10,000 nodes, and replaced after review (R10), after the other branch wrote
799,980 edges (11,940 nodes) of a kind:

| Case | Result of the query | Rows | Database hits | Seconds |
| --- | --- | --- | --- | --- |
| Worst case | false | 1,947 | 3,644 | 0.002 |
| Kinds of the other branch's writes, above the limit | no change read, limit reached | 970,009 | 2,489,333 | 0.188 |
| Common case | true | 1,896 | 3,535 | 0.002 |

Without `refresh_planner_statistics`, the plan of the kept shape starts from
`UnionNodeByLabelsScan` and expands from each node, as with it.

The GraphQL reads of the benchmark, each the first read of `data_changed` after the writes:

| Measurement | Branch that wrote | Written after the calculation | `data_changed` | Seconds |
| --- | --- | --- | --- | --- |
| GraphQL read | Another branch, a kind the impact does not name | 100,031 edges | false | 0.765 |
| GraphQL read | Another branch, a kind the impact does not name | 400,057 edges | false | 0.980 |
| GraphQL read | Branch of the impact | 10 nodes | true | 0.017 |
| GraphQL read | Another branch, a kind the impact names | 10,010 nodes | null | 1.252 |

A run that split the first case, after 100,000 edges written by another branch: the first GraphQL
read took 0.148 s and the next two 0.019 s and 0.018 s; the checker alone took 0.002 s and the
reader 0.003 s. The time of a first read after the writes is therefore not the query of
`data_changed`; what it is spent on was not measured.

The start from the edges, kept after review (owner decision of 2026-12-14, R10), measured on
2026-12-14 on the same machine, on the working tree on commit `6b3b4a6371` of
`ifc-3621-stage-schemas-2-staging` with the change of `DataChangedQuery`. The data: the generated
schema of the benchmark (4 kinds of 20 attributes and 1 relationship, 10 nodes of each kind on
`main`), an impact calculated on a branch, then another branch writing nodes of a kind that the
impact does not name (67 edges for each node), and the branch of the impact reading nothing it
wrote. The query ran without a limit that it reaches, timed in a benchmark test that is not
committed (median of 3 or 5 runs, both reads of the query):

| Variant of the query, 500,021 edges written by another branch | Seconds |
| --- | --- |
| First version: the branch filter and the mapping to nodes in one `WHERE` | 2.133 |
| The first read alone, same `WHERE` | 1.121 |
| The first read alone, the branch filtered in a `WITH ... WHERE` of its own | 0.708 |
| The second read alone (count of the edges up to the limit and one), with `ORDER BY` | 0.374 |
| The second read alone, without `ORDER BY` | 0.373 |

In the first version the planner expanded every edge read to its attribute before the branch
filter (an `Expand(All)` of 328,372 rows with no match); filtering the branch first removes it, and
the query keeps that shape. The `ORDER BY` of each read is free, because the index seek gives the
order.

The first version, by the number of edges written (seconds for the whole query, no match):

| Edges written by another branch | Seconds |
| --- | --- |
| 100,031 | 0.390 |
| 250,044 | 1.072 |
| 500,021 | 2.124 |
| 750,065 | 3.198 |
| 1,000,042 | 4.202 |

With the branch filtered first, the whole query costs about 2.2 µs for each edge (0.708 s plus
0.374 s for 500,021 edges), so `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT = 200_000` keeps the
query at the limit near 0.5 s. The checker with that limit, timed directly (median of 5):

| Written after the calculation | `data_changed` | Seconds |
| --- | --- | --- |
| 150,013 edges by another branch | false | 0.407 |
| 201,000 edges by another branch | null | 0.535 |
| Then 10 nodes by the branch of the impact | true | 0.010 |

The GraphQL reads of the benchmark with the kept shape and the limit of 200,000, each the first
read of `data_changed` after the writes, ran with
`uv run pytest "tests/benchmark/intensive/test_staged_schema_impact.py::TestBenchmarkStagedDataChangedRead" "tests/benchmark/intensive/test_staged_schema_impact.py::TestBenchmarkStagedDataChangedReadAtTheEdgeLimit" -s`
from `backend/` (4 passed in 123.47 s):

| Branch that wrote | Written after the calculation | `data_changed` | Seconds |
| --- | --- | --- | --- |
| Another branch, a kind the impact does not name | 50,049 edges | false | 1.152 |
| Another branch, a kind the impact does not name | 150,013 edges | false | 0.731 |
| Branch of the impact | 10 nodes | true | 0.077 |
| Another branch, a kind the impact names | 201,000 edges | null | 1.739 |

As with the earlier shape, the first GraphQL read after the writes spends most of its time outside
the query, which was not measured.

### Measurements of the staged schema view (SC-003)

Measured on 2026-12-14, on the same machine (8 CPUs, AMD EPYC 9R45, 30 GB of memory), with Neo4j
2026.10.1 enterprise started by testcontainers, on commit `21f9cdf065` of
`ifc-3621-stage-schemas-4-staged-view`, after the fixes of the review of Phase 5: the view copies
the schemas in the step that reads them, its operation check processes the schema once and returns
it, and the entry's node cache keeps only the nodes of its kinds. Command, from the repository root:
`INFRAHUB_LOG_LEVEL=CRITICAL uv run pytest -v -s backend/tests/benchmark/intensive/test_staged_schema_reads.py --dist=no --codspeed`
(`-s` prints the reports; 3 passed in 324.47 s). The `models/base/` case loads `extension_contract.yml` and
`extension_peering_manager.yml` only (`staged_schema_files.py::EXAMPLE_EXTENSION_FILES`).

Each case stages its file on a new branch, with its calculation held and never run, then reads
`GET /api/schema` of that branch from the test client in the test process (one worker): five times
without `staged`, once with `staged=true` after the cache entry of the branch is cleared, then five
times with `staged=true`. pytest-codspeed runs each case twice; the table gives the second run, and
the first run differs by less than 0.03 s, except the first call of the core models (0.205 s, the
first schema build of the process). "Without" and "Repeated" are medians of five calls.

| Schema | Without `staged` | First call with `staged` | Repeated call with `staged` | First / without | Repeated / without |
| --- | --- | --- | --- | --- | --- |
| Core models, the staged file adds one kind | 0.050 | 0.105 | 0.051 | 2.09 | 1.03 |
| Core models, `models/base/`, the contract and peering manager extensions; the staged file changes two organization kinds | 0.108 | 0.446 | 0.110 | 4.12 | 1.02 |
| Core models and the generated schema of 1,000 kinds (no node); the staged file changes two of them | 1.083 | 4.131 | 1.091 | 3.82 | 1.01 |

SC-003 holds for a repeated call, and not for a first call, which takes 2.1 to 4.1 times a call
without `staged`. The parts of the first call (seconds, second run):

| Part of the first call | Core models | `models/base/` and extensions | Generated schema |
| --- | --- | --- | --- |
| Read of the schemas of the branch and of the default branch, with their copies | 0.004 | 0.005 | 0.005 |
| Operation check, which processes the schema once | 0.047 | 0.330 | 3.028 |
| Purge of the node cache of the copy | 0.000 | 0.000 | 0.001 |
| Other parts of the build | 0.004 | 0.003 | 0.003 |
| Response built from the staged schema | 0.050 | 0.108 | 1.094 |

The first call now processes the schema once. The measurement before these fixes (commit
`54ed0dea2c`, the same command without `-s`) gave 0.149, 0.782 and 7.231 s for the first call, so
2.89, 7.26 and 6.56 times a call without `staged`, with two processings of about 0.045, 0.33 and
3.05 s each. The processing alone takes about as long as building the response on the core models,
three times as long on `models/base/`, and 2.8 times as long on the generated schema, so the first
call stays above twice a call without `staged`. The owner decided on 2026-12-14 to state SC-003 as
the measured result: a first call processes the schema once, and a repeated call takes the same
time as a call without `staged`.

## R17. Limits and constants

New constants in `core/schema_change/constants.py`:

- `SCHEMA_CHANGE_STAGED_IMPACT_LOCK_TTL_SECONDS = 30 * 60`, the value IFC-3623 planned for the
  `before_merge` calculation lock;
- `SCHEMA_CHANGE_STAGED_IMPACT_COUNT_CONCURRENCY = 4`, the number of migration counts run at once;
- `SCHEMA_CHANGE_STAGED_IMPACT_LOCK_NAMESPACE = "schema-change-staged-impact"`;
- `SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE = "schema-change-staged-apply"`, the namespace of the
  apply lock of a branch (R19). The lock has no time to live, as the merge lock has none, so that
  it stays held while its worker runs and its holder can be checked;
- `SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR = "The worker that ran the apply stopped before the
  apply ended."`, the error of an apply that `infrahub recover apply` closes;
- `SCHEMA_CHANGE_STAGED_IMPACT_NOT_STARTED_ERROR = "The calculation could not be started."`, the
  error of an impact whose workflow could not be submitted (R3, step 8);
- `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT = 200_000`, the most edges that changed after the
  calculation, of every branch, that the check of `data_changed` reads (R10, R16 "Measurements");
- one fixed error text for each stage of a calculation (R5, step 7): taking the lock of the branch
  (`SCHEMA_CHANGE_STAGED_IMPACT_LOCK_ERROR`), reading the branch and its schema
  (`SCHEMA_CHANGE_STAGED_IMPACT_READ_ERROR`), the operation check, planning, the validations,
  the migration counts and storing the impact, of the form "The calculation
  failed while counting the migrations. The log of its task holds the details.".

The limit of 1,000 stored failing nodes per validation (`SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES`)
applies, as for every validation record.

## R18. Generated files and documents

- `schema/schema.graphql`, `schema/openapi.json` and the front-end generated types are regenerated,
  and so is `docs/docs/reference/message-bus-events.mdx` for `RefreshRegistryStagedSchema`.
- `dev/knowledge/backend/schema-changes.md` is close to its size limit, so a new
  `dev/knowledge/backend/schema-change-staging.md` describes staging, the impact calculation, the
  apply and the refusals; `schema-changes.md` and `schema-change-merge.md` link to it and drop the
  sentences that say no code writes an impact or sets `staged`. `branch-status.md` lists the
  discard mutation in the middleware lists.
- `docs/docs/schema/` gets a guide on staging a schema change and applying it, and the REST and
  GraphQL references are regenerated. The CLI reference in `docs/docs/reference/infrahub-cli/` is
  regenerated for `infrahub recover apply` (`uv run invoke docs.generate`), and the guide says when
  an operator runs it.
- `dev/knowledge/backend/schema-change-apply.md` describes the apply lock, the branch statuses and
  the write block of an apply, the detection of a stopped apply and its recovery (R19), and links to
  `merge-failure-recovery.md` for the shared components. `branch-status.md` lists the statuses
  `APPLYING` and `APPLY_FAILED`.
- A changelog fragment of type `added`, and one for the refusal of a merge of a branch with a
  staged change and `force` on the schema load.
- The note required by spec FR-020 in `dev/specs/ifc-3623-replay-migrations-on-merge/tasks.md`.

## R19. Recovering an apply that failed without a complete rollback, or whose worker stopped

**What a stopped apply leaves**: the coordinator rolls back only on an `Exception` raised in its own
process (`core/schema/update_coordinator.py:163-225`). When the worker of an apply stops, nothing
rolls back. Depending on when it stops:

1. before the schema is saved: nothing is written;
2. after the schema is saved, during the migrations: the branch has the new schema and schema hash,
   and its data is partly migrated. The migrations run as the workflow `SCHEMA_APPLY_MIGRATION`
   (`core/schema/migration_runner.py:103-125`), which can go on running on another worker;
3. during the final step: the schema and data are complete, and the schema change is still
   `staged` with no version.

In every case the apply application stays `running`, so without a recovery the staged change could
never be staged again, recalculated, applied or discarded. The global schema lock also stays held,
because it has no time to live (`lock.py:61-66`), until the lock cleanup task deletes it about 15
minutes after the worker asked for it. The same writes stay on the branch when the update fails and
the rollback of the coordinator raises.

**Decision** (owner, 2026-12-12; the statuses and the write block, owner, 2026-12-16): the apply
follows the failure pattern of a merge (`dev/knowledge/backend/merge-failure-recovery.md`).

- **The apply lock.** The apply takes `lock.registry.get(name=<branch>,
  namespace=SCHEMA_CHANGE_STAGED_APPLY_LOCK_NAMESPACE)` after the calculation lock of the branch and
  before `global_schema_lock()`, and holds it until the apply ends (R9). Its token names the worker
  and the time the worker asked for the lock (`lock.py::get_worker_id_from_lock_token`,
  `get_requested_at_from_lock_token`).
- **The branch statuses.** Two new `BranchStatus` values. The apply sets the branch to `APPLYING`
  once it holds its locks and has read the staged change, and gives the branch back its status
  from before the apply when the apply is applied, refused, or fails with a rollback that completed.
  The branch takes `APPLY_FAILED`:
  - when the rollback of the coordinator raises: the coordinator raises `SchemaUpdateRollbackError`,
    and the applier sets the status before it releases its locks, leaves the application `running`
    and does not close the migration records, as a merge whose rollback did not finish sets
    `MERGE_FAILED`;
  - when the worker stops, set by the detection below.
- **The write block.** While the branch is `APPLYING` or `APPLY_FAILED`, a cache key per branch
  (`schema_change:apply_protected:<branch>`, `staging/apply_write_blocker.py`), like
  `merge:protected`, makes `BranchStatusChecker.check_applying_status` refuse every write on the
  branch, data changes included, and every schema load, Git sync and merge of the branch, forced or
  not. The load route and the dropdown and enum mutations refuse before the global schema lock,
  with the recovery command in the text of `APPLY_FAILED`. When the cache lookup fails, the checker
  reads the branch status in the database. Under the global graph lock, the merge and the rebase
  read only the stored status of both branches
  (`BranchStatusChecker.check_stored_applying_status`), because a cache flush removes the write
  block while the status stays.
- **Detection, in the background.** `staging/apply_failure_identifier.py::StagedApplyFailureIdentifier`
  runs every minute from the workflow `staged-apply-watcher` and once when the API server starts, as
  the merge detection does. A branch still `APPLYING` whose apply lock names a worker that is not
  active, once the grace period after the worker asked for the lock has passed, is set to
  `APPLY_FAILED`. The grace period is the one of the merge detection
  (`config.SETTINGS.main.merge_failure_grace_period_seconds`); no new setting. The scan also
  reconciles the write-block keys against the branch statuses. An absent lock is not flagged.
- **Refusals, on each request.** `staging/apply_gate.py::StagedApplyGate` combines the stored status
  of the branch, the `running` apply application of the staged change (R2), and the apply lock as
  `staging/apply_lock_reader.py::StagedApplyLockReader` reads it: `HELD` when an active worker holds
  it or its holder asked for it less than the grace period ago, `LEFT` when a worker that is not
  active holds it past the grace period, and `ABSENT` when no lock is stored or its token names no
  worker (`WorkerLiveness.list_active_worker_ids` gives the active workers):
  - the branch is `APPLY_FAILED`: a stopped apply (`STOPPED`);
  - the task that reads holds the apply lock, which only the applier does: a `running` application
    is one that an earlier apply left (`LEFT_RUNNING`), and with none there is no apply; the lock
    and the workers are not read;
  - a `running` application started less than the grace period ago: an apply runs;
  - no `running` apply application: no apply when the lock is `ABSENT`, an apply runs when it is
    `HELD`, and a lock left by a stopped worker (`LOCK_LEFT`) when it is `LEFT`, whose text names
    the wait for the lock cleanup and `infrahub recover apply <branch>`;
  - a `running` application: an apply runs when the lock is `HELD`, a stopped apply (`STOPPED`)
    when it is `LEFT`, and a stopped apply whose lock no worker holds (`STOPPED_WITHOUT_LOCK`) when
    it is `ABSENT`.

  Stage, recalculate, apply and discard are refused for a stopped apply with a message that names
  `infrahub recover apply <branch>`, and `--force` when the lock is absent
  (`staging/apply_state.py::describe_unfinished_apply`, raised by
  `staging/apply_gate.py::StagedApplyGate`). The refusals of R11 do not change otherwise: the change
  is still staged, so a merge of the branch is refused.
- **The command.** A second subcommand of the existing `recover` group, `infrahub recover apply
  [branch]`, in `cli/recover.py` next to `infrahub recover merge`, with the same options: `--yes`
  skips the confirmation, and `--force` recovers a branch still `APPLYING` whose apply lock is
  absent. Without `--force`, an apply with a migration record `running` is refused, because the
  migration workflow can still write; the refusal tells the operator to check that every task
  `Apply schema migrations` of the branch has ended, then to recover with `--force`, because a
  worker that stops during a migration leaves its record `running`. With `--force`, the recovery
  sets that record to `failed`. A `waiting` record refuses nothing, because the recovery sets the
  step to `failed` first and a migration workflow that starts later writes nothing (owner,
  2026-12-16). It builds `StagedApplyRecoverer`
  (`core/schema_change/staging/apply_recoverer.py`), which finds:
  - each branch in `APPLY_FAILED`, without `--force`;
  - each branch still `APPLYING` whose apply lock names a worker that is not active, past the grace
    period; with the lock absent, only with `--force`, which covers the case where the lock cleanup
    task deleted the lock before the detection read it;
  - each other branch whose apply lock names a worker that is not active, past the grace period:
    the recovery only clears its locks.

  For each blocked branch it:
  1. sets a branch still `APPLYING` to `APPLY_FAILED`, so a run that stops part way leaves a branch
     that the next run recovers without `--force`;
  2. when the branch has a `running` application, sets its step to `failed` in one statement that
     locks the step and checks that no migration record of the step is `running`
     (`SchemaChangeRepository.fail_stopped_apply_step`); a `running` record refuses the recovery
     without `--force`, and with `--force` the same statement sets that record to `failed` with the
     error added to its errors, so a run that stops after it is not refused by the record. An
     application that already ended refuses the recovery with
     `SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ALREADY_ENDED_ERROR` before any rollback. It then rolls
     back the writes at the step's timestamp on the branch with `GraphRollbacker` and
     `RollbackScope.AT_TIMESTAMP`, as the coordinator does; restores the branch's schema hash and
     `schema_changed_at` with `DestinationSchemaRealigner` (`core/merge/schema_realigner.py`), from
     the `schema_changed_at` the apply application stored before the apply; the rollback and the
     restore each run again after a transient database error
     (`database/__init__.py::retry_db_transaction`), because the recovery runs outside a
     transaction; then sets the application and its step to `failed` with
     `SCHEMA_CHANGE_STAGED_APPLY_STOPPED_ERROR` and closes the migration records as
     `SchemaChangeMarkFailedQuery` does. The schema change stays `staged`, so the schema owner can
     apply it again. When the statement sets nothing, because the apply ended during the rollback,
     the report is `failed` with `SCHEMA_CHANGE_STAGED_APPLY_RECOVERY_ENDED_DURING_ROLLBACK_ERROR`;
  3. clears the impact lock and the apply lock of the branch and the global schema lock with
     `locks/cleaner.py::StaleLockCleaner`, which deletes a lock only when its holder is not an
     active worker. With `--force`, it also deletes the apply lock and the global schema lock when
     their token names no worker (`StaleLockCleaner.clear_if_token_unreadable`), because those
     locks have no time to live (owner, 2026-12-14);
  4. sets the branch to `OPEN` and lifts the write block.

  A failed step names the step and its error, and leaves the branch `APPLY_FAILED`, so the next run
  finds it again without `--force`. The command prints only the recoverable branches of the preview,
  asks for confirmation, and passes their names to `StagedApplyRecoverer.recover`, which skips any
  other branch, as `recover merge` pins its recovery to the previewed branch. It does not call
  `recover` when the preview holds no recoverable branch. It prints each final report once: the
  refusals of the preview and the reports of the recovery (owner, 2026-12-14).

  Workers read the restored schema hash through their recurring branch refresh
  (`tasks/recurring.py`), as after `infrahub recover merge`.

**What is shared with `infrahub recover merge`**: `GraphRollbacker`, `DestinationSchemaRealigner`
and `StaleLockCleaner`, which are components already, and the pattern of a branch status, a write
block in the cache, a detection task and a recovery that lifts the block. The merge's write
protection of main, its proposed change and its range of timestamps have no counterpart in an apply,
so `MergeFailureRecoverer` is not changed.

**Alternatives rejected**:

- Closing the stopped apply in the next discard or stage request, with no rollback. The branch would
  keep the new schema with partly migrated data, and the history would hold no `applied` record for
  it.
- One `infrahub recover` command that finds either a merge or an apply. Two subcommands keep each
  preview, confirmation and `--force` about one case.
- A recurring job that rolls back stopped applies. The rollback deletes data, so an operator starts
  it; the recurring job only flags the branch and keeps it blocked.
- Detection on each request only, from the `running` application and the apply lock (the first
  design). The lock cleanup task deletes the apply lock, so the recovery needed `--force`, and
  nothing blocked a forced schema load or a Git sync from writing on top of the apply that was not
  recovered.
- Branch deletion as the only recovery. Main cannot be deleted.

## R20. Events of staging, a discard and an apply

**Decision** (owner, 2026-12-12, spec FR-022): three events in a new module
`events/schema_change_action.py`, written as `dev/guides/backend/creating-events.md` describes and
modelled on the merge:

| Event | `event_name` | Sent by | Fields |
| --- | --- | --- | --- |
| `SchemaChangeStagedEvent` | `infrahub.schema_change.staged` | `core/schema_change/staging/stager.py::SchemaChangeStager`, after the store (R3, step 8); not when the diff is empty | `branch_name`, `schema_change_id` |
| `SchemaChangeDiscardedEvent` | `infrahub.schema_change.discarded` | `SchemaChangeStagedDiscard`, after the delete matched the staged change | `branch_name`, `schema_change_id` |
| `SchemaChangeAppliedEvent` | `infrahub.schema_change.applied` | `StagedSchemaChangeApplier`, after the apply succeeds (R9, step 8) | `branch_name`, `schema_change_id`, `version`, `schema_hash` |

- `get_resource` returns `prefect.resource.id` `infrahub.schema_change.<schema_change_id>`,
  `infrahub.branch.name` and `infrahub.schema_change.id`; `get_related` keeps the account, branch
  and event metadata of `InfrahubEvent`.
- `get_messages` returns `RefreshRegistryStagedSchema(branch=<branch_name>)` (R14). Pull request 4
  of the stack adds it, because the cache arrives there.
- The apply sends `SchemaUpdatedEvent` with `EventMeta.from_parent(parent=<applied event>)`, as
  `core/merge/post_merge.py:137-157` does for `BranchMergedEvent`, so the automations that react to
  a schema update still run and the event list nests them. `SchemaUpdateNotifier` therefore takes
  the meta of the `SchemaUpdatedEvent` from its caller: a load passes its own, as it does today, and
  the apply passes one built from its applied event. The apply refreshes the registry and the
  worker's schema hash first, then sends the applied event, then `SchemaUpdatedEvent`, through
  `schema/load_applier.py::SchemaChangeAppliedNotifier`, so the applier imports no event module.
- No event holds the operations, the diff or the impact: `InfrahubEvent` can be read anonymously
  when anonymous read access is on (`graphql/schema.py:82-91`).
- A refused or failed apply, a recalculation and `infrahub recover apply` send no event, as a
  refused or failed merge sends none. A branch deletion sends only `BranchDeletedEvent`.
- GraphQL: one type `SchemaChangeEvent` in `graphql/types/event.py` with `schema_change_id`, mapped
  for the three event names in `EVENT_TYPES`, as `ArtifactEvent` serves two artifact events
  (`:241-249`, `:316-317`). Without it they fall back to `StandardEvent` (`:59`).
  `task_manager/event/query.py::PrefectEventData._return_event_specifics` returns `schema_change_id`
  from the resource `infrahub.schema_change.id` for these event names, because the field is not null.
- Each event name is added to `core/constants/__init__.py::EventType`, as
  `backend/tests/unit/event/test_event.py::test_event_type_mapping` requires for every event. This adds
  the names to the enumeration of `CoreWebhook.event_type` in the core schema, so
  `backend/tests/unit/core/schema/fixtures/processed_internal_and_core_schema.json` is written again
  with `uv run python -m tests.unit.core.schema.processed_schema_fixture` (run from `backend/`).
- `docs/docs/reference/infrahub-events/` is regenerated (`uv run invoke docs.generate`).

**Alternatives rejected**: events for a refused or failed apply, which the merge does not send;
events with no GraphQL type, which the event list would show as generic events.

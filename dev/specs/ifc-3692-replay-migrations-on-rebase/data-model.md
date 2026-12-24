# Data Model: Ordered schema changes at rebase

**Date**: 2026-12-22 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) |
**Research**: [research.md](research.md)

The records of a schema change, their edges and their indexes are described in
`dev/knowledge/backend/schema-changes.md`. This document states what a rebase adds to them and
what it changes. A name marked "proposed" is not approved yet.

## Records that exist and that a rebase writes for the first time

### Schema change application, type `rebase`

Model: `core/schema_change/models.py::SchemaChangeApplication`. The type exists in
`core/schema_change/enums.py::SchemaChangeApplicationType`, and no code writes it today.

Values that a rebase sets:

- `application_type`: `rebase`.
- `target_branch`: the branch that is rebased. Every step of the rebase writes to this branch or
  to the global branch. This property is `branch` today; it is renamed for every application
  type (decision 10; [research.md](research.md), R14).
- `source_branch`: the default branch. For a merge it is the merged branch, and for a load and
  an apply it is null.
- `at`: the rebase time, which is the end time of the diff of the branch.
- `branched_from`: the `branched_from` of the branch before the rebase.
- `status` and `error`: see "Statuses of an application of a rebase".

Rules:

- A rebase creates an application when it has at least one step, or when the gate refuses it
  (FR-007; [research.md](research.md), R3). A rebase that is accepted with no step creates none.
- A branch holds at most one application of the type `rebase`. Each rebase removes the earlier
  one when it starts, with its steps, their migration records and validation records, and the
  schema changes that it owns.
- The deletion of a branch deletes the application in the same way (FR-012).
  `core/schema_change/queries/branch_deletion.py::SchemaChangeDeleteByBranchQuery` reaches an
  application today through a step of one of the branch's own schema changes, which a rebase
  application with only steps of the default branch does not have. The deletion selects it by
  `target_branch` and type.

### Step

Model: `core/schema_change/models.py::SchemaChangeStep`. One step for each schema change that the
rebase applies, in this order: the default branch's schema changes in version order, then the
branch's.

- A step holds the migration records of its run, as a step of a merge does.
- A step also holds the validation records of its checks before any write (FR-013). In a merge
  those records are on the steps of the pre-merge result, and the steps of the application hold
  none.
- A step with no operation is `skipped`.

### Migration record and validation record

Models: `SchemaChangeMigration` and `SchemaChangeValidation`. No new field.

## Statuses of an application of a rebase

The values are those of `core/schema_change/enums.py::SchemaChangeApplicationStatus`. No value is
added.

- `running`: the gate accepted the plan and created the application. The graph of the branch can
  hold the move and the writes of some steps.
- `applied`: the last step and the final check succeeded, and the changes to the stored schema
  changes of the branch are written. The branch is `OPEN` only after the stored start times are
  removed.
- `refused`: the gate refused the rebase before any write. `error` holds the refusal text.
- `rolled_back`: a step or the final check failed, and the rollback completed.
- `failed`: a rollback did not complete. The next rebase or the watcher runs it again.

Statuses of the steps when the application closes, as in a merge
(`dev/knowledge/backend/schema-change-merge.md`):

- `refused`: a `waiting` step becomes `not_reached`; a `skipped` step stays `skipped`.
- `rolled_back`: an `applied` step becomes `rolled_back`, the `running` step becomes `failed`,
  and a `waiting` step becomes `not_reached`.

## New values

### Two properties on the `Branch` vertex (approved, decision 6)

Model: `core/branch/models.py::Branch`.

- `rebase_started_at`: the time at which a worker started a rebase of the branch. Null when no
  rebase runs or stopped.
- `status_before_rebase`: the status of the branch before that rebase: `OPEN`, `NEED_REBASE` or
  `NEED_UPGRADE_REBASE`. Null when `rebase_started_at` is null.

Rules:

- The worker sets both in the transaction that sets `NEED_REBASE`, after it took the rebase
  lock.
- `rebase_started_at` is later than the `branched_from` that the branch has at that moment. A rebase
  whose start time is not later is refused, because the end of a stopped rebase compares the two.
- Only `core/rebase/state_store.py::RebaseBranchStateStore` writes them. A save of a `Branch` object
  does not write them, and does not write the status while the database holds `rebase_started_at`,
  because the object can have been read before the rebase started.
- Both are cleared in the transaction that ends the rebase: the one that sets `OPEN` after a
  success, or the one that restores `status_before_rebase` after a refusal or a rollback.
- `merge_started_at` on the same vertex has the same use for a merge.

### Start time of an edge before the rebase (temporary edge property)

`rebase_previous_from` (approved, 2026-12-24), on every edge type that carries a `branch` property.

- The move of every rebase sets it to the `from` of each edge that it moves. An edge that holds
  it was moved, so a move that stopped between two batches can continue or be restored.
- The restore pass of a rollback sets `from` back from it and removes it.
- The removal pass of a successful rebase removes it.
- A branch that is `OPEN` holds no edge with this property
  ([research.md](research.md), Point 7).
- No index: every pass starts from the index on the `branch` property of each edge type.

### Schema change that an application owns (FR-010)

A schema change that the upgrade rebase builds for the default branch's changes from before the
upgrade.

- It is a `SchemaChange` record with its operations, with no `branch` property.
- Proposed edge: `OWNS_SCHEMA_CHANGE`, from the application to the schema change.
- No read of the schema changes of a branch returns it, because those reads select by `branch`.
- It is deleted with its application.

### Index

`SchemaChangeApplication(target_branch)`, in `core/graph/index.py`. The read of the rebase
application of a branch, the removal of the earlier one and the deletion of a branch use it.
`SchemaChangeApplication(uuid)` and `SchemaChangeApplication(source_branch)` exist.

The loads of a branch hold the same `target_branch` as its rebase application, so each of these
reads also filters on the application type ([research.md](research.md), R14).

### Rebase lock

Namespace: `branch-rebase` (approved, 2026-12-24), with the branch name as the name of the lock. No
expiry. Its token names the worker that holds it, as the apply lock does. A rebase, the end of a
stopped rebase and the deletion of a branch hold it while they write. It is stored in the cache, not in
the graph. `core/schema_change/staging/apply_state.py::StagedApplyStateReader` reads it, built
with this namespace.

## State of a branch during a rebase

Status of the branch, `rebase_started_at` and the application, at each point of
[plan.md](plan.md) ("What a rebase does, in order"):

- Before the rebase: any of `OPEN`, `NEED_REBASE`, `NEED_UPGRADE_REBASE`; null; the application
  of the earlier rebase, or none.
- After step 3: `NEED_REBASE`; set; none.
- After a refusal (step 5): the status from before; null; `refused`.
- After step 5, accepted: `NEED_REBASE`; set; `running` with steps, none with no step.
- During the batches of step 6: the same. A part of the open edges of the branch holds the
  stored start time, and `branched_from` is unchanged.
- After step 6: the same. Every open edge of the branch holds the stored start time, and
  `branched_from` is the rebase time. The edges that the branch closed before the rebase time are
  unchanged.
- After a rollback: the status from before; null; `rolled_back` with steps, none with no step.
  The edges of the branch are those from before the rebase.
- After step 9, with steps: `NEED_REBASE`; set; `applied`.
- After step 11: `OPEN`; null; `applied` with steps, none with no step. No edge holds the stored
  start time, and no edge of the branch ends before the rebase time.

What a stopped rebase reads, and what ends it ([research.md](research.md), R8):

- `rebase_started_at` set and the application `running` or `failed`: the rebase is rolled back.
- `rebase_started_at` set and the application `applied`: the closed edges are deleted, the
  stored start times are removed, and the branch is set to `OPEN`, or to `NEED_UPGRADE_REBASE`
  when that was its status before the rebase.
- `rebase_started_at` set, no application of this rebase, and `branched_from` earlier than
  `rebase_started_at`: the stored start times are restored, and the status is restored.
- `rebase_started_at` set, no application of this rebase, and `branched_from` at or after
  `rebase_started_at`: the rebase had no step and its move ended. The closed edges are deleted,
  the stored start times are removed, and the branch is set to `OPEN`, or to `NEED_UPGRADE_REBASE`
  when that was its status before the rebase, because the end of a stopped rebase runs no graph
  migration.

## What a rebase changes in the stored schema changes of the branch

`core/schema_change/rebase_updater.py::RebaseSchemaChangeUpdater` writes these today in the
transaction of the graph rebase. They move to the first closing transaction, after the last step,
so that a rollback has none to undo (FR-008):

- the names in the stored operations of the branch, for the kinds and the fields that the
  default branch renamed;
- the removal of an operation that a rule of the plan left out, and of a schema change that is
  left with no operation;
- the new versions and parents.

For a branch that was open at the upgrade, the schema changes built for the branch replace its
loads in the same transaction (FR-010).

## Relationships

- A rebase application has steps; each step belongs to one schema change of the default branch
  or of the rebased branch.
- A schema change of the default branch can hold one step of a rebase for each branch that was
  rebased over it. `InfrahubSchemaChangeNode.steps` lists "one for each load, merge, rebase or
  apply that holds it" ([plan.md](plan.md), "Open points of the plan").
- A rebase application can own schema changes (FR-010).

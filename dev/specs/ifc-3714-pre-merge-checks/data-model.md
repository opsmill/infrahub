# Data model: the pre-merge result

**Feature**: `ifc-3714-pre-merge-checks` | **Spec**: [spec.md](spec.md) | **Research**: [research.md](research.md)

The records are vertices outside the branch-aware graph, as the other schema change records are
(`dev/knowledge/backend/schema-changes.md`). Nothing here has history.

## Stored records

### `SchemaChangeImpact` of type `before_merge` (existing label, new use)

At most one for each branch (FR-008).

Existing properties that the pre-merge result uses:

- `uuid`, `impact_type` (`before_merge`), `branch`, `status` (`running`, `done`, `failed`);
- `calculated_at`: the time of the request while it runs, then the time the calculation read;
- `calculated_by`, `task_id`, `error`;
- `refusals`: the refusals of the merge as a whole (renamed field, renamed kind, staged schema
  change). A refusal names a number of nodes and no node ID (FR-022);
- `branched_from`, `schema_hash` (hash of the schema of the branch);
- `branch_version`, `default_branch_version`: stored from the plan, not compared;
- `resolutions_hash`: now the hash of R8, compared when `out_of_date` is read.

New properties:

- `stage` (text): what a running calculation is doing. The request sets "Waiting for a worker to
  start the calculation"; the worker replaces it when it starts. Also written for a staged impact.
- `default_branch_schema_hash` (text): hash of the schema of the default branch at the calculation.
- `staged_schema_change_id` (text or absent): the staged schema change of the branch at the
  calculation.

`invalid_operations` and `schema_error` stay empty for this type.

Rules, enforced in `SchemaChangeImpact.__post_init__` and by the statements:

- only a `running` impact holds `stage`;
- a `done` impact of type `before_merge` holds `branched_from`, `schema_hash` and
  `default_branch_schema_hash`;
- the result is refused when `refusals` is not empty, a step is `conflict`, or a data-diff
  validation did not pass. "Refused" is not stored and is not a status (FR-002).

### `SchemaChangeStep` under an impact (existing label)

One for each planned step, `default_on_branch` first, then `branch_on_default`; `position` counts
from 0 across both.

- `direction`: `default_on_branch` or `branch_on_default`;
- `status`: `passes`, `would_fail`, `conflict`, `not_checked` or `skipped`;
- `error`: the refusal of a `conflict` step;
- `summary`, `source_schema_change_id`, `left_out_operations`: as for a step of a merge application;
- `target_version` (new property, integer or absent): the version that the schema change would get
  on the default branch; set for a `branch_on_default` step that applies an operation and is not
  `conflict` or `not_checked`.

Edges: `SCHEMA_IMPACT_HAS_STEP` from the impact; `SCHEMA_CHANGE_HAS_STEP` from the schema change
that the step read.

### `SchemaChangeMigration` under a step of a pre-merge result (existing label)

`status` is `planned`. `kind_counts` holds, for each kind, the number of nodes that the merge would
migrate, counted on the nodes of the merge's scope at the calculation (FR-020, R7). A migration
that cannot be counted has no `kind_counts` and a `kind_counts_unknown_reason`. Cause edges as for
a staged impact. The steps of both directions hold migration records.

### `SchemaChangeValidation` (existing label)

- Under a step (`SCHEMA_STEP_HAS_VALIDATION`): one for each constraint that the step validates,
  with its cause edges.
- Under the impact (`SCHEMA_IMPACT_HAS_VALIDATION`, new edge type in
  `enums.py::SchemaChangeEdgeType`): one for each constraint that the data diff raises (FR-001). No
  step, no cause edge.

Each stores at most `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` failing node IDs and the total.

### Removed

Every node of the kinds `CoreSchemaValidator` and `CoreSchemaCheck` (FR-016). Both kinds are
branch-agnostic, so their nodes are on the global branch only. The kinds stay in the core schema,
described as deprecated.

### `SchemaChangeApplication` of a merge (existing label)

A merge application can hold no step. A merge of a branch with no schema change that is refused
for a conflict on data or a violated data-diff constraint stores one with the status `refused` and
the text of the refusal (FR-014). An accepted merge of such a branch stores none.

## Values that are not stored

- **Lock of a calculation**: cache key of the lock `<branch>` in the namespace
  `schema-change-before-merge-result`, time to live 60 seconds, renewed while the flow runs.
- **Status as the query returns it**: `FAILED` for a stored `running` record whose calculation is
  not running (R5): with the not-started error when it waits for longer than the setting
  `main.merge_failure_grace_period_seconds`, and with the stopped error when a worker started it
  and its lock is not held.
- **`out_of_date`**: compared at each read (R8).
- **`merge_application`**: the latest merge application of the branch, read at each read.

## States of a pre-merge result

- No record: since the upgrade, the checks never ran for the branch and no merge of it was refused
  by its validations. The query returns null.
- `running`: created by a request, which deleted the earlier record, with the waiting stage. The
  flow writes each later stage.
- `done`: written by the flow when it ends, or by a merge that its validations refuse, in one
  statement that deletes the earlier record.
- `failed`: written by the flow when a stage raised, by the request when the submission raised, or
  by a worker that starts a waiting calculation after the time of the setting.

Transitions:

- request → `running` (earlier record deleted);
- `running` → `done` or `failed`, by the flow that holds the ID;
- any → `done`, by a merge that its validations refuse (`store_done`), under a new ID; a flow that
  still runs then writes nothing;
- any → no record, by the deletion of the branch.

## In-memory types (frozen dataclasses)

In `core/schema_change/before_merge/`:

- `BeforeMergeReading`: the plan (`MergeSchemaPlan`), the refusals that belong to no step, the
  data-diff constraints with their conflicted fields, and `BeforeMergeFacts`.
- `BeforeMergeFacts`: `calculated_at`, `branched_from`, `schema_hash`,
  `default_branch_schema_hash`, `staged_schema_change_id`, `resolutions_hash`, `branch_version`,
  `default_branch_version`.
- `BeforeMergeStepValidation`: a `PlannedStep`, its status, its validation outcomes, its target
  version.
- `BeforeMergeValidation`: the step validations in order, the data-diff validation outcomes, and
  what the merge raises from (the validation outcomes by schema change, the constraint result).
- `BeforeMergeMigrationCounts`: the planned migrations of each step with their counts, or a reason
  for no count.
- `BeforeMergeResult`: the reading, the validation and the counts. `BeforeMergeRecordBuilder`
  turns it into the stored records.
- `RequestedCalculation`: `started`, `task_id`.

## Graph migration

Migration `m087_delete_schema_validators` (graph version 87) deletes the nodes of the two
deprecated kinds. The kinds stay in the stored schema (R13). The migration calculates nothing
(FR-010).

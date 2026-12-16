# Data model: staged schema change and its impact

**Date**: 2026-12-11 | **Spec**: [spec.md](spec.md) | **Research**: [research.md](research.md)

The records are internal vertices outside the branch-aware graph model, as
`dev/knowledge/backend/schema-changes.md` describes. They are frozen dataclasses in
`backend/infrahub/core/schema_change/models.py`, serialized by `record_serializer.py`. No release
holds them yet, so the new fields need no data migration (spec, "Assumptions").

## Records and edges

```text
(SchemaChange {status: staged})-[:SCHEMA_CHANGE_HAS_OPERATION]->(SchemaChangeOperation)      existing
(SchemaChangeImpact {impact_type: staged})-[:SCHEMA_IMPACT_HAS_SCHEMA_CHANGE]->(SchemaChange) new
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_STEP]->(SchemaChangeStep {direction: direct})        existing type, first writer
(SchemaChange)-[:SCHEMA_CHANGE_HAS_STEP]->(SchemaChangeStep)                                  existing
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_MIGRATION]->(SchemaChangeMigration {status: planned})    existing type, first planned writer
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_VALIDATION]->(SchemaChangeValidation)                    existing type, first writer
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_MIGRATION {cause}]->(SchemaChangeMigration) existing
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_VALIDATION {cause}]->(SchemaChangeValidation) existing type, first writer
(SchemaChangeApplication {application_type: apply})-[:SCHEMA_APPLICATION_HAS_STEP]->(SchemaChangeStep)   new value
```

Rules:

- A branch holds at most one schema change with the status `staged`. Staging replaces it (spec
  FR-001).
- An apply of the staged change is in progress while the staged change has a step under an
  application of type `apply` with the status `running`, and the apply lock of the branch is held
  by an active worker or the apply started less than the grace period ago. The schema change's own
  status does not mark it, because a load's schema change is `running` too (research R2).
- A `running` apply application whose lock no worker holds, or is held by a worker that is no
  longer active, after the grace period, is a stopped apply. One that the holder of the apply lock
  finds is one that an earlier apply left. It stays `running` until `infrahub recover apply`
  sets it to `failed` (research R19). An apply whose update failed and whose rollback did not
  complete also leaves its application `running`, with the branch `APPLY_FAILED`.
- The branch of an apply has the status `APPLYING` while the apply runs, and `APPLY_FAILED` when the
  rollback of a failed update did not complete or the worker of the apply stopped. Both statuses
  block every change on the branch, with a cache key `schema_change:apply_protected:<branch>`, until
  the apply ends or `infrahub recover apply` returns the branch to `OPEN` (research R19).
- A branch holds at most one impact of type `staged`. It is linked to the branch's staged change.
- The impact of a staged change has zero steps while `running`, `failed`, or when an operation is
  invalid; otherwise one step with the direction `direct`, linked to the staged change.
- When a staged change is deleted (staging again, and the discard), the applications of type
  `apply` that hold a step of it are deleted in the same statement, with their steps and the
  migration and validation records of those steps. A refused or failed apply leaves such an
  application while the schema change stays `staged`, so without this rule the application, its
  step and its records would stay with no schema change. `SchemaChangeStageQuery` does it; the
  discard statement must do it too.
- The apply and the discard name the staged change that the user reviewed (`schema_change_id` of
  `SchemaChangeStagedApply` and `SchemaChangeStagedDiscard`), because a new staging replaces the
  staged change. A request whose ID is not the staged change of the branch is refused (409) and
  changes nothing. The discard statement starts from that ID and deletes nothing when the change is
  not `staged` on the branch; the apply flow checks the ID again before it creates its application.
- The forced rebase of an upgrade (`replace_with_upgrade_schema_change`) deletes the schema changes
  of the branch that are not `staged`. The staged change, its operations and its impact are kept,
  and the impact then reads `out_of_date` (spec, "Edge cases").
- A statement that deletes an impact (`SchemaChangeStageQuery`, `SchemaChangeImpactReplaceQuery`)
  or sets its status (`SchemaChangeImpactCompleteQuery`, `SchemaChangeImpactFailQuery`) first
  writes on the impact (`SET impact._write_lock = true`, then `REMOVE`), which takes the lock of
  the impact, and only then matches its steps or reads its status. Neo4j does not evaluate a
  `MATCH` or a `WHERE` again after a wait for a lock, so without the write two statements on one
  impact could both set its status, and a deletion could leave the step that a completion created.
- `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE` is added to `core/schema_change/enums.py::SchemaChangeEdgeType`,
  so the branch data deletion, which loops over `DatabaseEdgeType`, does not read it.

## SchemaChange (existing)

No new field. The status `staged` gets its first writer.

| Status | Meaning in this feature |
| --- | --- |
| `staged` | the change is staged on `branch`, including while an apply of it runs and after a refused or failed apply; `version` and `applied_at` are not set |
| `applied` | the apply succeeded; `version`, parent and `applied_at` are set as for a load |

Transitions:

```text
staged ──apply succeeds──> applied
staged ──apply refused or failed, or a stopped apply recovered──> staged
staged ──discard, staging again, branch deletion──> deleted (with operations and impact)
```

`source` is `user`. `summary` is built as a load builds it.

`InfrahubSchemaChange(ids: [String!])` reads schema changes of the request's branch by ID: it
combines with `status` (both must match) and with `limit`, `offset` and `count`; an empty list
returns no schema change, and an ID of a schema change of another branch returns nothing.

## SchemaChangeImpact (changed)

| Field | Type | Notes |
| --- | --- | --- |
| `uuid` | text | existing |
| `impact_type` | `before_merge`, `staged` | `staged` is new |
| `branch` | text | existing. For `staged`: the branch the change is staged on |
| `status` | `running`, `done`, `failed` | new, enumeration `SchemaChangeImpactStatus` |
| `error` | text, optional | new. Set when `status` is `failed`: a fixed text that names the stage that failed; the exception is in the task's log (research R5) |
| `task_id` | text, optional | new. The ID of the task that calculates the impact, stored when it starts; the task's log holds the exception of a failed calculation |
| `calculated_at` | text | existing. For `staged`: the staging or recalculation time while `running`, then the time the calculation started reading. GraphQL returns it as a `DateTime`, as the other times of the schema change types |
| `calculated_by` | text | existing. The account that staged or requested the recalculation |
| `branched_from` | text, optional | existing, now optional. The branch's `branched_from` at the calculation; set only when `done` |
| `schema_hash` | text, optional | new. The branch's `schema_hash.main` at the calculation; set only when `done` |
| `invalid_operations` | JSON text | new. A list of `{position, reason, current_value}`; `[]` when none |
| `schema_error` | text, optional | new. The error of a schema that the operations produce but that is not valid, as a schema load shows it; set only when every operation fits (research R8) |
| `resolutions_hash` | text | existing. For `staged`: the hash of no resolution |
| `refusals` | list of text | existing. For `staged`: empty |
| `branch_version`, `default_branch_version` | integer, optional | existing. Not set for `staged` |

`invalid_operations` entries:

| Key | Type | Notes |
| --- | --- | --- |
| `position` | integer | the operation's stored `position` |
| `reason` | `element_removed`, `value_changed`, `element_exists` | enumeration `SchemaChangeInvalidOperationReason` |
| `current_value` | JSON value | null for `element_removed`; the element's definition on the branch for `element_exists` |

The staged change is invalid when `invalid_operations` is not empty or `schema_error` is set.

`SchemaChangeImpact.__post_init__` raises a `ValueError` for the combinations that no write
produces, with one rule for each status:

- a `running` impact holds no `branched_from`, `schema_hash`, `invalid_operations`, `schema_error`
  or `error`;
- a `done` impact holds `branched_from` and `schema_hash`, and no `error`;
- a `failed` impact holds `error`, and no `branched_from`, `schema_hash`, `invalid_operations` or
  `schema_error`;
- no impact holds `schema_error` together with `invalid_operations`. `complete_impact` raises a
  `ValueError` for this combination before it writes.

Not stored, calculated when read (research R10):

- `out_of_date`: true when the branch's current `schema_hash.main` or `branched_from` differs from
  the stored value; null while `running` or when `failed`.
- `data_changed`: true when a node of a kind that a migration or validation record of the impact
  names, or of a kind that inherits from it, changed on the branch or the global branch after
  `calculated_at`; null while `running`, when `failed`, or when none of the edges read changed a
  node of the kinds and more edges, of every branch, changed after `calculated_at` than
  `SCHEMA_CHANGE_STAGED_DATA_CHANGE_EDGE_LIMIT`.

Transitions:

```text
(created running) ──calculation ends──> done
       │                   └──raises──> failed
       └──staging again, recalculation, discard, apply success, branch deletion──> deleted
```

A recalculation and an apply replace the impact: they delete it with its step and records and
create a new one, in one statement.

## SchemaChangeStep (existing)

No new field. A step of a `staged` impact has the direction `direct`, the position 0, the status
`passes` or `would_fail`, no `at`, and `left_out_operations` empty. The status `conflict` and
`not_checked` are not used (spec FR-009).

A step of an `apply` application has the direction `direct` and the statuses of a step of a load:
`running`, `applied`, `failed`, plus `not_reached` for a refused apply.

## SchemaChangeMigration (changed)

| Field | Type | Notes |
| --- | --- | --- |
| `kind_counts` | JSON text | new. A list of `{kind, node_count, deleted_count}`, ordered by kind; `[]` for a record that is not `planned`. The record refuses entries that are not in strictly increasing order of kind |
| `kind_counts_unknown_reason` | text, optional | new. Set on a `planned` record that is not counted, because it selects nodes by what a migration that runs before it in the same change writes: `kind_renamed`, `attribute_renamed`, `inheritance_changed` or `kind_removed` (`SchemaChangeMigrationCountUnknownReason`). `kind_counts` is then `[]`, and GraphQL returns `kind_counts` as null (research R7, "Migrations that are not counted") |

A `planned` record never changes status. `nbr_migrations_executed` stays null on it. Project C2
later adds the number of nodes completed to each entry.

`kind_counts` example, for making `serial` unique on `DcimDevice` with 3 profiles and 2 templates
that set it:

```json
[
  {"kind": "ProfileDcimDevice", "node_count": 3, "deleted_count": 3},
  {"kind": "TemplateDcimDevice", "node_count": 2, "deleted_count": 2}
]
```

`DcimDevice` has no entry, because the migration changes no device (research R7; spec FR-004).

GraphQL returns the `planned` records of a staged impact in `migrations` of each operation that
caused them, after the records of the applications of the schema change, and each migration record
returns `causes`: the `position` of each operation with a `SCHEMA_OPERATION_CAUSED_MIGRATION` edge to
it and the `cause` of the edge, in the order of the position, empty when it has no edge. This holds
for the records of an application step too.

## SchemaChangeValidation (existing)

No new field. Records of a staged impact hang from its step and are linked to the operations that
caused them, as the IFC-3623 data model defines. GraphQL returns these links as `causes` of each
validation record, as for a migration record. A checker that raises gives a record with the
result `error`, and the calculation goes on.

## SchemaChangeApplication (changed)

`application_type` gains `apply`: one apply of a staged change. `branch` is the branch the change
is staged on. Statuses: `running`, `applied`, `refused` (an invalid operation or a validation that
did not pass), `failed` (the update raised and was rolled back, or `infrahub recover apply` rolled
back a stopped apply, or an apply whose rollback did not complete). `error` holds the refusal text or the error.

| Field | Type | Notes |
| --- | --- | --- |
| `branch_schema_changed_at` | text, optional | new. For `apply`: the branch's `schema_changed_at` before the apply, which `infrahub recover apply` restores (research R19). Not set for other types |

The step of an `apply` application stores the start of the apply in its existing `at` field until
the update starts. After the calculation, the apply sets `at` to a second timestamp, in a statement
that commits before the update writes; the update, its migrations and `applied_at` use that
timestamp, which the recovery rolls back. The application keeps the start of the apply, which the
grace period of a running apply counts from.

## Values that are not records

- `StagedOperationProblem` (frozen dataclass): `position`, `reason`, `current_value`.
- `StagedOperationCheck` (frozen dataclass): `problems` (a tuple of `StagedOperationProblem`),
  `schema_error` (text or `None`) and `schema` (the processed schema, set only when there is no
  problem and no schema error), what `StagedOperationChecker` returns.
- `MigrationKindCount` (frozen dataclass): `kind`, `node_count`, `deleted_count`. Defined in
  `core/migrations/query/selection.py` and imported from `core/migrations/shared.py`.
- `BuiltImpact` (frozen dataclass): the steps, planned migrations and validation outcomes that
  `SchemaChangeImpactBuilder` returns before the repository stores them.
- `PlannedMigration` (frozen dataclass): a migration of the candidate (`SchemaUpdateMigrationInfo`,
  which holds its causes), its `kind_counts`, `None` when the migration is not counted, and its
  `kind_counts_unknown_reason`. The repository stores `[]` for counts that are `None`.
- `ImpactCalculationFacts` (frozen dataclass): `calculated_at`, `branched_from` (both `Timestamp`)
  and `schema_hash`, what `complete_impact` stores of a calculation.
- The staged schema: a `SchemaBranch` built in memory and cached in each worker, never stored.

## Indexes

New, in `backend/infrahub/core/graph/index.py`:

- `SchemaChangeImpact(uuid)`: every read of an impact's steps and records, and the completion write
  of a calculation, start from the impact's ID. IFC-3623 planned it for T088.

Existing and used: `SchemaChange(branch)` (the staged change of a branch),
`SchemaChange(uuid)` (also the start of the `InfrahubSchemaChange` read with `ids`, with a hint), `SchemaChangeImpact(branch)`, `SchemaChangeStep(uuid)`,
`SchemaChangeValidation(uuid)`, `Branch(name)` (the stored schema hash that the staged schema view
reads with the ID of the staged change). `DataChangedQuery` starts from the existing range indexes
on `from` of each edge type of the data graph, and on `to` of `IS_RELATED`, `HAS_SOURCE` and
`HAS_OWNER` (research R10).

## What the deletion of a branch deletes

Unchanged: `SchemaChangeDeleteByBranchQuery` already deletes the impacts of every type with their
steps and records, then the operations and the schema changes of the branch, which includes the
staged change. `DETACH DELETE` removes `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`. An application of type
`apply` has the `branch` of the staged change and a step linked to it, so the first part of the
statement, which deletes the applications of the branch that hold a step of a schema change of the
branch, deletes it with its step and records. A component test proves both (spec FR-019); it
creates the apply application through `start_staged_apply` and `mark_staged_failed`.

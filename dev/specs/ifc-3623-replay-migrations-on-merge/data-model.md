# Data model: schema change records for a merge and a before-merge result

**Date**: 2026-11-25 | **Spec**: [spec.md](spec.md) | **Research**: [research.md](research.md)

The records are internal vertices, as `dev/knowledge/backend/schema-changes.md` describes: frozen
dataclasses in `backend/infrahub/core/schema_change/models.py`, written through a repository,
outside the branch-aware graph model. No edge between records has a `branch` property.

## Records and edges

```text
(SchemaChange)-[:SCHEMA_CHANGE_HAS_OPERATION]->(SchemaChangeOperation)            existing
(SchemaChange)-[:SCHEMA_CHANGE_HAS_PARENT]->(SchemaChange)                        existing
(SchemaChange)-[:SCHEMA_CHANGE_HAS_STEP]->(SchemaChangeStep)                      new
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_STEP]->(SchemaChangeStep)      new
(SchemaChangeImpact)-[:SCHEMA_IMPACT_HAS_STEP]->(SchemaChangeStep)     new
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_MIGRATION]->(SchemaChangeMigration)          new
(SchemaChangeStep)-[:SCHEMA_STEP_HAS_VALIDATION]->(SchemaChangeValidation)        new
(SchemaChangeApplication)-[:SCHEMA_APPLICATION_HAS_VALIDATION]->(SchemaChangeValidation)   new
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_MIGRATION {cause}]->(SchemaChangeMigration)   existing
(SchemaChangeOperation)-[:SCHEMA_OPERATION_CAUSED_VALIDATION {cause}]->(SchemaChangeValidation) new
```

Removed: `SCHEMA_CHANGE_HAS_APPLICATION` and `SCHEMA_APPLICATION_HAS_MIGRATION`.

Rules:

- A step has exactly one parent: an application or an impact.
- A step has at most one schema change. It has none only after the branch of a skipped step is
  deleted.
- A validation record has exactly one parent: a step of an impact, or an application directly,
  for the validations of the final check of a merge, which belong to no single schema change
  (research, R9). A step of an application has no validation record. No edge links an impact to a
  validation record directly (research, R28).
- The new edge types are added to `core/schema_change/enums.py::SchemaChangeEdgeType`, so the
  branch data deletion, which loops over `DatabaseEdgeType`, does not read them.

## SchemaChange (existing)

Two changes:

- `source` gains the value `upgrade`, for the schema change that the forced rebase creates for a
  branch that was open at the upgrade (research, R18). A schema change with the source `upgrade`
  has no step and no application.
- A rebase rewrites the stored operations of the branch's schema changes, and their summary, for
  the kinds and fields that the default branch renamed (research, R26).

This feature reads only the schema changes with the status `applied`. The planner, the copies of
a merge, the name update of a rebase and the version of the next schema change never read a schema
change with the status `staged` (research, R28).

## SchemaChangeApplication (changed)

One load, merge or rebase that applied one or more schema changes to a branch.

| Field | Type | Notes |
| --- | --- | --- |
| `uuid` | text | existing |
| `branch` | text | existing. The branch that the schema changes were applied to. For a merge: the default branch |
| `application_type` | `load`, `merge`, `rebase` | new |
| `source_branch` | text, optional | new. For a merge: the branch that was merged |
| `branched_from` | text, optional | new. For a rebase: the `branched_from` of the branch before the rebase. Not set in this feature |
| `status` | see below | changed |
| `at` | text | existing. For a load: the timestamp of its one step. For a merge: the merge timestamp |
| `error` | text, optional | existing. Set for `refused`, `failed` and `rolled_back` |
| `created_at`, `created_by`, `updated_at`, `updated_by` | text | existing |

Statuses:

| Status | Set when |
| --- | --- |
| `running` | the application is created |
| `applied` | a load ends, or the last step of a merge succeeded and the copies are written (research, R3) |
| `refused` | a merge is refused before any write to the default branch |
| `failed` | a load fails; or a merge stopped after its first write and its rollback did not complete; or the failure detection found a `running` or `applied` application of a merge whose worker stopped |
| `rolled_back` | a merge failed and its rollback completed, in the merge or in the recovery |

`skipped` is removed from the application and is a status of a step.

Transitions of a merge's application:

```text
running -> applied
running -> refused
running -> rolled_back
running -> failed -> rolled_back      (recovery)
applied -> failed -> rolled_back      (the failure detection or a rollback that did not complete, then the recovery)
applied -> rolled_back                (recovery, when the worker stopped before MERGED; or the merge itself, when it fails after the copies are written and before MERGED)
```

Retention (FR-011):

- an application of a merge with the status `refused`, `failed` or `rolled_back` is deleted, with
  its steps and their migration and validation records, when the next merge of the same
  `source_branch` starts, and when that branch is deleted;
- an `applied` application of a merge is kept.

## SchemaChangeStep (new)

One schema change inside an application or an impact.

| Field | Type | Notes |
| --- | --- | --- |
| `uuid` | text | time-ordered UUID |
| `position` | integer | order inside its parent, from 0 |
| `direction` | `direct`, `branch_on_default`, `default_on_branch` | see "Direction" below |
| `status` | see below | one enumeration, with one group of values for each kind of parent |
| `at` | text, optional | the timestamp of every graph write of the step. Set when the step starts. Never set in an impact |
| `summary` | text | the summary of the schema change, kept so that a step without a schema change still has a name |
| `source_schema_change_id` | text | the ID of the schema change whose operations the step read. The completion of a merge and its undo read it; GraphQL does not return it |
| `left_out_operations` | JSON text | a list of `{position, operation, reason}`; `[]` when none |
| `error` | text, optional | the refusal text of a `conflict` step, or the error of a `failed` step |
| `created_at`, `updated_at` | text | |

Direction:

- `direct`: a schema change applied to the branch that it is stored on. In this feature: the one
  step of a load.
- `branch_on_default`: a schema change of the branch, applied to the default branch's schema and
  run on the default branch's nodes.
- `default_on_branch`: a schema change of the default branch, run on the nodes that came from the
  branch.

Statuses of a step of an application:

| Status | Set when |
| --- | --- |
| `waiting` | the application is created and the step has not started |
| `running` | the step starts; `at` is set in the same write |
| `applied` | the step's migrations ended without an error |
| `failed` | the step raised |
| `rolled_back` | the step was applied, and a later step of the same merge failed |
| `skipped` | every operation of the step was left out |
| `not_reached` | the merge was refused, or failed before the step started |

Statuses of a step of an impact:

| Status | Meaning |
| --- | --- |
| `passes` | the step can be applied and no validation failed |
| `would_fail` | at least one validation failed or could not run |
| `conflict` | the step cannot be applied to the schema of its target branch, which is the default branch for `before_merge`; `error` holds the reason |
| `not_checked` | a step before it has the status `conflict` |
| `skipped` | every operation of the step was left out |

`left_out_operations`: each entry holds the position of the operation in its schema change, the
operation as `SchemaOperation.model_dump(mode="json", exclude_unset=True)` writes it, and one reason.
In the operation, `value` and `previous_value` are JSON values, not JSON text as on a
`SchemaChangeOperation` vertex, and an operation that was given no `value` or `previous_value` has
no such key. The reasons:

`already_removed_on_default_branch`, `already_removed_on_branch`, `removed_on_default_branch`,
`removed_on_branch`, `already_exists_on_default_branch`, `already_exists_on_branch`,
`added_and_removed_on_branch`, `added_and_removed_on_default_branch`, `included_in_addition`,
`already_renamed_on_default_branch`, `already_renamed_on_branch`,
`conflict_resolved_for_default_branch`, `conflict_resolved_for_branch` (research, R5).

The operations that a step applies are the operations of its schema change without the left-out
positions. After a successful merge, the step is linked to the default branch's copy, which holds
only the applied operations, in the default branch's names as the planner moved them, and
`left_out_operations` holds the rest, in the branch's stored form (research, R3).

## SchemaChangeMigration (changed)

- It hangs from a step, not from an application. `position` is the order inside its step.
- Its links to the operations that caused it (`SCHEMA_OPERATION_CAUSED_MIGRATION`, `cause` is
  `stated` or `derived`) are written in the statement that creates it, as today. The operations
  are those of the step's schema change, matched by their stored `position`. A step that leaves
  out operations has each cause mapped to the stored position first, by the planner or, for a
  candidate built again, by the step runner (research, R8).
- After a successful merge, the statement that writes the copies moves the links of the merge's
  migration records from the branch's operations to the operations of the copy (research, R3).
  The copy's operations are numbered from 0, so the statement maps each stored position of the
  branch's schema change to the position of the same operation in the copy.
- The deletion of the operations or of the record deletes its links (`DETACH DELETE`).
- `status` gains `planned`: a migration that a step of an impact would run. A planned
  record never changes status.
- A planned record is linked to the operations that would cause it, as a record of an
  application is. The migrations of an operation (`list_operation_migrations`) read only the
  records under a step of an application, so they leave out the planned records.

## SchemaChangeValidation (new)

One constraint validated on one schema path, for one step of an impact or for the
final check of a merge.

| Field | Type | Notes |
| --- | --- | --- |
| `uuid` | text | |
| `position` | integer | order inside its parent, from 0: by schema kind, field, property, then constraint name. `StepValidationRunner` returns its outcomes in this order, and the repository stores the index of each outcome |
| `constraint_name` | text | the constraint name of the response, for example `attribute.optional.update` |
| `path_type`, `schema_kind`, `field_name`, `property_name` | as on a migration record | the schema path, without the schema ID |
| `result` | `passed`, `failed`, `error` | |
| `error` | text, optional | set when the result is `error` |
| `failing_nodes_total` | integer | the number of distinct failing nodes; 0 when passed |
| `failing_node_ids` | list of text | at most `SCHEMA_CHANGE_VALIDATION_MAX_FAILING_NODES` (1,000) |
| `failing_node_details` | list of text | the same length as `failing_node_ids`; an empty text when the checker gives no detail |
| `created_at` | text | |

Rules (FR-010):

- `passed`: `failing_nodes_total` is 0 and both lists are empty.
- `failed`: `failing_nodes_total` is at least 1. The lists hold the first nodes in the order the
  checker returned them.
- `error`: the checker raised. `failing_nodes_total` is 0 and both lists are empty.
- The kind and the display label of a failing node are not stored.
- A page of validation records is read without the two lists, as a
  `SchemaChangeValidationSummary` for each record; only the read of the failing nodes of given
  records returns the lists (owner, 2026-12-08, T080a).

Links to the operations that caused it (`SCHEMA_OPERATION_CAUSED_VALIDATION`):

- Only a validation record of a step of an impact has links. The records of a
  merge's final check have none.
- `cause` is `stated` or `derived`, with the meaning it has on the link to a migration record.
- The operations are those of the step's schema change, matched by their stored `position`. The
  causes of the step's candidate are mapped to the stored positions first (research, R8).
- A pair of one operation and one validation record has at most one link. An operation that is
  both a stated and a derived cause is stored as `stated`, as for a migration record.
- Written in the statement that creates the validation records. The deletion of the operations or
  of the record deletes its links (`DETACH DELETE`).

## SchemaChangeImpact (new)

What one or more schema changes would run on a branch, calculated without applying them. One for
each branch and `impact_type`.

This pull request holds the record, its label, its edge to its steps, its indexes and its deletion
with the branch. Nothing writes or reads an impact yet: the calculation, its mutation and its
query moved to a following pull request (owner, 2026-12-07). The `planned` migration records, the
steps of an impact, and the validation records under a step with their links to operations also
have no writer in this pull request: `create_validation_records` of `MergeApplicationRepository`
writes validation records under a step and has no caller.

This feature has one type, `before_merge`: what a merge of the branch would run on the default
branch. The spec and the GraphQL contract call it the before-merge result. Project D1 of the
design document adds the type `staged`, the impact of the staged schema change of any branch,
the default branch included (research, R28).

| Field | Type | Notes |
| --- | --- | --- |
| `uuid` | text | |
| `impact_type` | `before_merge` | the enumeration `SchemaChangeImpactType` |
| `branch` | text | for `before_merge`: the branch that would be merged |
| `calculated_at` | text | the time the calculation started reading |
| `calculated_by` | text | the account that requested it, or the system user for a merge |
| `branch_version` | integer, optional | the highest applied version of the branch at the calculation |
| `default_branch_version` | integer, optional | the highest applied version of the default branch at the calculation |
| `branched_from` | text | the `branched_from` of the branch at the calculation |
| `resolutions_hash` | text | for `before_merge`: a hash of the resolutions of the conflicts on schema vertices |
| `refusals` | list of text | refusals of the merge as a whole, which belong to no step: for `before_merge`, each refusal of FR-034 with its text. The impact's status is refused when the list is not empty |

The steps of a `before_merge` impact have the direction `branch_on_default`, in the branch's
version order.

Not stored: `out_of_date`. It is true when one of `branch_version`, `default_branch_version` and
`branched_from` that the impact stores differs from its current value. A fact that the impact does
not store is not compared (research, R13). A `before_merge` impact stores all three.

Lifecycle:

- created by each calculation, which deletes the impact of the same branch and type before it in
  the same transaction;
- deleted with its steps and their records when the branch is deleted;
- a `before_merge` impact is kept after a merge, until the branch is deleted.

Every read of the steps and records of an impact starts from its `uuid`. Only the lookup of the
impact of a branch and type starts from `branch`.

## Indexes

Declared in `backend/infrahub/core/graph/index.py` (research, R21):

- `SchemaChangeStep(uuid)`
- `SchemaChangeApplication(source_branch)`
- `SchemaChangeImpact(uuid)`, declared by the following pull request with its reads (T088)
- `SchemaChangeImpact(branch)`
- `SchemaChangeValidation(uuid)`
- `SchemaChangeMigration(uuid)`, for the causes of a migration record read by its ID

Existing and kept: `SchemaChange(uuid)`, `SchemaChange(branch)`, `SchemaChangeApplication(uuid)`.

## What the deletion of a branch deletes

In this order, each in batches, in one query outside a transaction:

1. the migration and validation records of the steps of the applications of the branch's own
   schema changes whose `branch` is the deleted branch (its loads);
2. the applications of step 1, each with its steps;
3. the applications whose `source_branch` is the deleted branch and whose status is not
   `applied`, with their steps, the records of the steps and the validation records of the final
   check;
4. the impacts of the branch, of every type, with their steps and records;
5. the operations of the branch's schema changes, then the schema changes.

Kept:

- an `applied` application of a merge of the deleted branch, with its steps. A step that was
  linked to a schema change of the deleted branch, which is a skipped step, loses that edge and
  keeps `summary`, `source_schema_change_id` and `left_out_operations`;
- every schema change of the default branch.

## What a merge writes, in order

| Moment | Write |
| --- | --- |
| The gate starts | delete the application of the previous merge of the branch that is not `applied` |
| The validations of the gate pass | create the application (`running`) and one step for each schema change of the plan (`waiting`, or `skipped`) |
| The plan, a refusal of FR-034, or a validation of the gate refuses the merge | application `refused` with the error; steps `not_reached`, except a `skipped` step, which stays `skipped` (decided without the owner on 2026-12-07). A refusal of FR-034 belongs to no step, so its text is only in the application's `error`. A refusal by the data conflict gate of the entry point (research, R11) stores no application |
| A step starts | step `running` with `at` |
| A step runs | its migration records, `waiting` then `running` then `applied` or `failed` |
| A step ends | step `applied` |
| Before the first step that saves the schema | `previous_updated_at` and `previous_updated_by` copied from `updated_at` and `updated_by` on every schema vertex and its attribute and relationship vertices (research, R8) |
| The last step ended | the validation records of the final check, under the application |
| The last step ended | one statement: the copies on the default branch, the steps moved to them, the links of their migration records moved to the copies' operations, application `applied`. A copy takes its step's timestamp as `created_at` and `applied_at`, so the history lists the copies in the order of their versions. Its `updated_at` is the time of the write, its `source` is the source of the schema change that the step read, and its summary is built from its own operations (decided without the owner on 2026-12-07) |
| A step fails | after the graph rollback: application `rolled_back`, or `failed` when the rollback did not complete; steps and migration records as in research, R10. With `failed`, an applied step and an applied migration record stay `applied` until the recovery sets the application to `rolled_back` (decided without the owner on 2026-12-07) |
| The final check fails | the validation records of the final check stay under the application; then as "A step fails" |
| The write of the copies fails | the statement writes nothing; then as "A step fails" |
| The data diff constraints refuse the merge after the gate created the application (research, R11, item 4) | application `refused` with a fixed text that holds no value of a node (`failed` with the text of a failed merge when the rollback did not complete); steps `not_reached` (decided without the owner on 2026-12-07, T074) |
| Another error after the gate created the application and before the graph merge (such as a database error in the constraint validation) | after the graph rollback: application `rolled_back` with the text of a failed merge, or `failed` when the rollback did not complete; steps `not_reached` (review fix, 2026-12-08) |
| The graph merge fails | after the graph rollback: application `rolled_back`, or `failed` when the rollback did not complete; steps `not_reached` |
| The merge fails or is cancelled after the copies are written and before `MERGED` | after the graph rollback: the copies are deleted and the steps moved back (`undo_merge_completion`), then application `rolled_back`, or `failed` when the rollback did not complete (decided without the owner on 2026-12-07, T074) |

The first three writes and the step start are required: when one fails, the merge fails. The
migration records report progress and are best effort, as they are for a load.

## Timestamps of one merge

```text
merge timestamp          graph merge, and `at` of the application
step 1 `at`              first step "default branch on branch"
...
step k `at`              last step "default branch on branch"
step k+1 `at`            first step "branch on default branch": schema save and migrations
...
step k+n `at`            last step "branch on default branch"
```

Each step's migrations receive the earlier timestamps as `operation_ats`; its schema save does not
(research, R8). The rollback receives the merge timestamp and the `at` of every step that
started.

The final check writes nothing to the graph, so it has no timestamp.

## What a rebase writes

In the transaction that moves `branched_from`:

- every rebase: the stored operations of the branch's applied schema changes, with the names that
  the default branch changed since the old `branched_from` (research, R26);
- the rebase of a branch whose graph version is lower than the version of this feature: the
  branch's schema changes are deleted, with their steps and records, and one or two applied schema
  changes with the source `upgrade` are created: the first holds every rename and the second every
  other operation (research, R18). A swap or a chain of renames refuses the rebase before any
  write, with the advice to make the branch's changes again on a new branch, and to make each rename
  that reuses a name in a separate schema load. The deletion runs without batches inside
  the rebase transaction, because `CALL { ... } IN TRANSACTIONS` needs an auto-commit transaction.
  This is acceptable because the branch holds only the schema changes loaded between the upgrade
  and its rebase (research, R18, "Why replaces"). Decided without the owner on 2026-12-07: the
  first `upgrade` schema change takes the version after the last schema change that the default
  branch applied at or before the branch's new `branched_from`, with that schema change as its
  parent (version 1 and no parent when there is none); the second takes the next version and the
  first as its parent; both have `created_at`, `updated_at` and `applied_at` equal to the rebase
  time, and `created_by` and `updated_by` equal to the system user.

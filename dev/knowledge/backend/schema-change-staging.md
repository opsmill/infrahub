# Staged Schema Changes

> Part of: `dev/knowledge/backend/` | Related: [schema-changes.md](schema-changes.md), [schema-change-recording.md](schema-change-recording.md), [schema-change-merge.md](schema-change-merge.md)

A staged schema change is a `SchemaChange` with the status `staged`: its operations are stored, and
nothing is applied to the branch. Its impact is a `SchemaChangeImpact` of type `staged`, linked to it
by `SCHEMA_IMPACT_HAS_SCHEMA_CHANGE`. The repositories below write and read both. No API, flow, or
command calls them yet. The records are described in [Schema Changes](schema-changes.md#the-records-and-their-edges).

## The statements of a staged schema change and its impact

`SchemaChangeRepository` (`StagedSchemaChangeReader` is the protocol of the read):

- `stage_schema_change` (`SchemaChangeStageQuery`): in one statement, deletes the staged schema
  change that the branch holds, then creates the new one (source `user`, the summary built from its
  operations), its operations, and a `running` impact linked to it. The deletion takes the
  operations of the replaced schema change, its impact with the step and records of the impact, and
  each `apply` application that holds a step of it, with the steps of that application and their
  records. The applied schema changes of the branch and the staged schema change of another branch
  are not matched. It returns the IDs of the new schema change and of the new impact. The statement
  locks nothing when the branch holds no staged schema change, so two stagings of one branch that
  run at the same time would each create one: the caller does not stage on one branch twice at the
  same time.
- `get_staged_schema_change` (`SchemaChangeStagedQuery`): the staged schema change of a branch with
  its operations in the order of position, and the `at` of a `running` `apply` application that
  holds a step of it, or `None` for that time. A branch with no staged schema change gives `None`.
  When two stagings ran at the same time and the branch holds two staged schema changes, it reads
  the one with the latest `created_at`, then the highest `uuid`; the index on `SchemaChange(branch)`
  finds the staged schema changes of the branch, and no index on `created_at` is needed to order
  them.

The query orders the operations by `position` in Cypher, and the serializer raises `ValueError`
when the positions it reads are not 0 to the number of operations minus 1, in order.
`SchemaChangeAppliedListQuery` orders the operations of each applied schema change the same way.

`impact_repository.py::SchemaChangeImpactRepository` (`StagedImpactStore` is its protocol):

- `replace_staged_impact` (`SchemaChangeImpactReplaceQuery`): deletes the `staged` impact of the
  branch with its step and records, and creates a `running` one linked to the staged schema change.
  When the schema change given is not stored, is of another branch, or is not `staged`, it returns
  `None` and writes nothing.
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
- `get_impact` and `get_schema_change_impacts`: one impact by its ID, and the impact of each schema
  change of a set by the ID of the schema change. A schema change has at most one impact: a staging
  creates its impact on a new schema change, and a replacement locks the schema change and deletes
  every `staged` impact of the branch before it creates one. `get_schema_change_impacts` raises
  `ValueError` when it reads a second impact of one schema change.

A new impact holds `calculated_at` (the time it was requested), `calculated_by`, the hash of no
conflict resolution as `resolutions_hash`, and no refusal. No statement sets `task_id`.
`invalid_operations` is JSON text, `[]` when none: each entry holds the `position` of the operation
in the staged schema change, the `reason` (`element_removed`, `value_changed`, or `element_exists`),
and `current_value`: `null` for `element_removed`; for `value_changed`, the value of the property, or
the name and the namespace of the node for a rename of a node; for `element_exists`, the definition
of the element. The impact stores no schema diff: the migrations and validations of the impact,
with their causes, describe what the change does.

`complete_impact` and `fail_impact` write only to an impact that is `running` and still linked to a
schema change, and return whether they wrote. Otherwise they write nothing: a calculation that ends
after its staged schema change or its impact was replaced, or after another statement closed the
impact, does not change the records.

The statements of `stage_schema_change`, `replace_staged_impact`, `complete_impact`, and
`fail_impact` first set and remove a property on the impact, which takes the write lock of the
vertex, and read the status or the steps of the impact only after that. Two statements on one
impact therefore run one after the other, and the second reads what the first committed: a
completion that waits behind a failure finds the impact `failed` and writes nothing, and a
replacement that waits behind a completion deletes the step the completion created.

A statement that writes to a staged schema change and to its impact (`stage_schema_change`,
`replace_staged_impact`, `complete_impact`) takes the write lock of the schema change first, then
that of the impact, so two of them cannot each wait for the lock that the other holds. A staging
matches the schema change again by its ID after its lock, because a status read before the wait is
not read again: a staging that waited behind a statement that set the schema change to `applied`
then deletes nothing.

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

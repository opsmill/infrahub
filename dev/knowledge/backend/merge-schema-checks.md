# Schema Checks at Merge and Rebase

> Part of: `dev/knowledge/backend/` | Related: [query-pattern.md](query-pattern.md), [diff-conflicts.md](diff-conflicts.md)

How merge, the merge of a proposed change, and rebase check schema changes against stored data, and which
data each check reads.

## Two views of the default branch

A constraint check reads the data through `get_query_filter_path(is_isolated=...)`:

| View | `is_isolated` | Data read |
|------|---------------|-----------|
| Branch view | `True` | The branch's changes, and the default branch as it was when the branch was created or last rebased |
| Merge view | `False` | The branch's changes, and the default branch's current data |

In the merge view, a node or value changed on both branches resolves to the branch's edge, because the checks order
edges by `branch_level` first. That is the data the merge would write.

The flag travels from `SchemaValidateMigrationData.is_isolated` to `SchemaConstraintValidatorRequest.is_isolated`
and then to `SchemaValidatorQuery.is_isolated`. The query field defaults to `True`, so a new checker or query that
does not pass the flag reads the branch view without an error.

✅ `query = await query_class.init(..., is_isolated=request.is_isolated)`

❌ `query = await query_class.init(...)`

The uniqueness and number checks read the default branch's current data in either view.

## Which nodes a check reads

Pass the request's node list to the query of an attribute check, as with the view. A constraint that the data diff
raises on an attribute lists the nodes, profiles and templates of the kind where that attribute changed, and the query
reads only those; without the list it reads every node of the kind, whatever the size of the change.

✅ `query = await query_class.init(..., is_isolated=request.is_isolated, node_uuids=request.node_uuids)`

❌ `query = await query_class.init(..., is_isolated=request.is_isolated)`

`SchemaValidatorQuery.match_nodes` writes the `MATCH` of these nodes. Only a checker that sets `reads_listed_nodes`
receives a list: set it only when checking the listed nodes is complete. The unique check of an attribute does not set
it, because a changed value can match a node that is not in the list. A constraint from a schema change, or on a
relationship, has no list and checks every node, and when the same constraint comes from both, the merged constraint
has no list.

## Which constraints run in which view

Merge (`core/merge/constraints.py::MergeConstraintValidator`) and rebase (`core/branch/tasks.py`) split the
constraints into two batches, keyed by constraint name and schema path:

- **Merge view**: the constraints of the source branch's own schema changes since it was created or last rebased,
  with the validators their migrations need (`MergeSchemaAnalyzer.calculate_source_validations`). A node created
  on the default branch after branching that breaks one of these changes refuses the merge or the rebase.
- **Branch view**: every other constraint, from the data diff and from the three-way schema diff
  (`MergeSchemaAnalyzer.calculate_validations`).

Merge computes both schema batches only when `MergeSchemaAnalyzer.has_schema_changes()` is true. It reads the diff
of `SchemaNode`, `SchemaAttribute` and `SchemaRelationship` vertices, and leaves out `SchemaGeneric`. Rebase
decides with `Branch.schema_differs_from_default_branch` instead.

Schema changes made on the default branch stay in the branch view, because the candidate schema cannot be trusted
for them. `SchemaBranch.update` builds the candidate by copying the source branch's value of every scalar that
differs, except where the source branch leaves the field unset, which keeps the default branch's value. So a value
that only the default branch changed is replaced by the source branch's older value whenever the source branch sets
that field. Checking that change against the default branch's current data would refuse nodes that the default
branch's schema allows.

For an allow-listed field (see [schema-load.md](schema-load.md)), `MergeSchemaAnalyzer.get_candidate_schema` gives
the candidate the source branch's value, `None` included, when the default branch did not change the field since the
branch was created, so a value cleared on the branch is not replaced by the default branch's value. It loads the
default branch's schema at the creation of the branch for this only when the schemas differ.

## Limits

- A schema change made on the default branch is checked against the branch's data only through the candidate schema,
  which can hold the branch's older value, so the check can miss nodes that break it.
- When both branches changed the same attribute, the branch's change is checked against a candidate attribute
  that holds the branch's older value of each property only the default branch changed, so the check can refuse a
  merge that combining both changes would allow.
- A dropdown choice removed on the branch is not checked against the default branch's current data:
  `SchemaBranch.update` merges lists of choices and keeps a choice that only the default branch still holds.
- An attribute renamed on the branch is matched by its new name, but a node created on the default branch after
  branching still stores the value under the old name, so the merge view misses that node. The rename migration at
  merge then moves the value to the new name, where it can break a regular expression or a mandatory flag added on
  the branch.
- A merge whose only schema changes are to generics runs none of the schema-change checks, because
  `has_schema_changes()` is false: a generic's `uniqueness_constraints` does not reach a node that has uniqueness
  constraints of its own, so no `SchemaNode` changes. The same condition skips the schema update of the default
  branch after the merge. Rebase checks these changes.
- A value cleared on the branch keeps the default branch's value in the candidate when the default branch changed
  the same field since the branch was created; for `parameters`, a change to any parameter counts. The diff reports
  the conflict. The deprecated top-level `regex`, `min_length` and `max_length` are not resolved this way.
- When the schema at the creation of the branch cannot be loaded, the candidate of the Schema Integrity check keeps
  the default branch's value of each field the branch cleared, and a warning names the branch.
- The Schema Integrity check of a proposed change reads the branch view, so it can pass while the merge of the
  proposed change is refused.

## Schema Integrity result after a refused merge

A refused merge of a proposed change records its violations as a failure of the Schema Integrity validator. When a
later pipeline or Schema Integrity check finds nothing to check, `ObjectConflictValidatorRecorder.clear_failure`
replaces that failure with a passing result. It replaces only a failure the validator completed before that run
started, so a merge refused while the run was in progress keeps its failure.

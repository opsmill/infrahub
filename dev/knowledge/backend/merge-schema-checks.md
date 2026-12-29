# Schema Checks at Merge and Rebase

> Part of: `dev/knowledge/backend/` | Related: [query-pattern.md](query-pattern.md), [diff-conflicts.md](diff-conflicts.md), [schema-change-merge.md](schema-change-merge.md), [schema-change-rebase.md](schema-change-rebase.md)

The [pre-merge schema checks](schema-change-merge.md#the-before-merge-result) and a merge share
the step and data validators. The merge skips validation when the plan, a rename, or a diff
conflict [refuses the merge](schema-change-merge.md#the-checks-before-the-first-write).
A rebase runs the same validators with the same gate, on its own plan ([Schema Changes at
Rebase](schema-change-rebase.md)).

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

## Which constraints a merge runs

A merge applies the schema changes of both branches as ordered steps
([Schema Changes at Merge](schema-change-merge.md)) and validates them at two points. A step runs no
validation.

- **Before the first write**, in this order:
  - `UnstoredBeforeMergeCheck` validates each step that applies a schema change of the branch to the
    default branch: the constraints of the step's candidate, which applies the step's operations to the
    schema of the default branch after the steps before it, without the constraints that a later step
    of the same direction replaces. It reads the merge view (`is_isolated=False`) with no node list, so
    every node of the kind, and runs at most `SCHEMA_CHANGE_STEP_VALIDATION_CONCURRENCY` steps at a
    time. A failed validation refuses the merge with `MergeSchemaChangesRefusedError`.
    The schema changes of the default branch are not validated here.
  - When the plan has a final schema, `MergeConstraintValidator` checks the constraints that the
    data diff raises, with their node lists, against that schema in the branch view
    (`is_isolated=True`). The data diff uses the branch's kind names. For a kind the default branch
    renamed, the check uses its name in the final schema (`PlannedKindRenames`). It leaves out the
    diff nodes of `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and
    `SchemaRelationship`, and skips a violation on a field that has a diff conflict. A violation
    raises `MergeConstraintsViolatedError` only if no step validation already refused the merge.
- **After the last step**, the final check validates the difference between the default branch
  schema at `branched_from` and its schema after the steps. It checks every node on the default
  branch without a node list. Failure rolls back the merge. A plan with no steps skips this check.

## Which constraints a rebase runs

A rebase runs two groups of validations before its first write, and one after its last step, with the
validators of the merge:

- Before its first write, it validates each step that applies a schema change of the branch: the constraints of the step's
  candidate, on every node, in the merge view (`is_isolated=False`). The candidate holds the schema
  of the default branch, so a node of the default branch that breaks a schema change of the branch
  refuses the rebase, for example a node that holds a dropdown choice that the branch removed.
- Before its first write, it checks the constraints that the data diff raises, with their node lists, against the final
  schema of the plan, in the branch view (`is_isolated=True`). The final schema holds the schema
  changes of both branches, so a node of the branch that breaks a schema change of the default
  branch refuses the rebase, for example a value that does not match a regular expression that the
  default branch changed.

- After its last step, it validates the difference between the schema of the default branch at the
  earlier `branched_from` and the schema of the branch after the steps, on every node of the branch
  ([The final check](schema-change-rebase.md#the-final-check)). Failure rolls back the rebase. A plan
  with no steps skips this check.

The validations before the first write do not find a node of the branch that breaks a constraint of an
attribute, a relationship or a kind that the default branch renamed, because the node holds the
previous name until the steps migrate it. They also skip a violation on a field that has a diff
conflict, so they accept a value that the user kept for the branch and that breaks a constraint that
the default branch added. The final check finds both.

## Limits

- A merge in which one side renamed an attribute or a relationship and the other side changed its value is refused
  before any write (`RenamedFieldChangeDetector`): when the default branch renamed it and the branch changed its
  value on a node that the branch did not create, and when the branch renamed it and the default branch changed its
  value on a node where the diff holds a conflict on that field. The refusal names the field and the nodes, and
  says what to do.
- Merge and rebase: the check of the data diff before the first write names the attributes and relationships as the
  branch does, so it finds no constraint for a field that the default branch renamed; a node of the branch also holds
  such a field under its old name until the steps migrate it. The same applies to a node of a kind that the default
  branch renamed. The final check validates on every node each constraint that the difference between the two schemas
  raises, so the merge or the rebase is rolled back instead of refused when such a node breaks one, for example a
  regular expression that the default branch added to the renamed attribute, or the uniqueness of its values.

# Schema Checks at Merge and Rebase

> Part of: `dev/knowledge/backend/` | Related: [query-pattern.md](query-pattern.md), [diff-conflicts.md](diff-conflicts.md), [schema-change-merge.md](schema-change-merge.md)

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
    time. A validation that fails or raises refuses the merge with `MergeSchemaChangesRefusedError`.
    The schema changes of the default branch are not validated here.
  - `MergeConstraintValidator` validates the constraints that the data diff raises, with their node
    lists, against the schema that the plan ends with, in the branch view (`is_isolated=True`). The
    data diff names a kind as the branch does, so the check first gives each kind that the default
    branch renamed its name in that schema (`PlannedKindRenames`). It
    leaves out the diff nodes of `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` and
    `SchemaRelationship`, and skips a violation on a field that has a diff conflict. A violation
    refuses the merge with `MergeConstraintsViolatedError`.
- **After the last step**, the final check validates the difference between the schema of the default
  branch at `branched_from` and its schema after the last step, which holds the schema changes of both
  branches, on every node of the default branch, with no node list. A failure rolls the merge back.

## Which constraints a rebase runs in which view

Rebase (`core/branch/tasks.py`) splits the constraints into two batches, keyed by constraint name and
schema path. It computes the schema constraints only when `Branch.schema_differs_from_default_branch` is
true:

- **Merge view**: the constraints of the branch's own schema changes since it was created or last
  rebased, with the validators their migrations need (`MergeSchemaAnalyzer.calculate_source_validations`).
  A node created on the default branch after branching that breaks one of these changes refuses the
  rebase.
- **Branch view**: every other constraint, from the data diff and from the three-way schema diff
  (`MergeSchemaAnalyzer.calculate_validations`).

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

- Rebase: a schema change made on the default branch is checked against the branch's data only through the
  candidate schema, which can hold the branch's older value, so the check can miss nodes that break it.
- Rebase: when both branches changed the same attribute, the branch's change is checked against a candidate
  attribute that holds the branch's older value of each property only the default branch changed, so the check
  can refuse a rebase that combining both changes would allow.
- Rebase: a dropdown choice removed on the branch is not checked against the default branch's current data:
  `SchemaBranch.update` merges lists of choices and keeps a choice that only the default branch still holds.
- Rebase and the Schema Integrity check of a proposed change: a value cleared on the branch keeps the default
  branch's value in the candidate when the default branch changed the same field since the branch was created; for
  `parameters`, a change to any parameter counts. The diff reports the conflict.
- When the schema at the creation of the branch cannot be loaded, the candidate of the Schema Integrity check keeps
  the default branch's value of each field the branch cleared, and a warning names the branch.
- The Schema Integrity check of a proposed change keeps the combined calculation: it validates the candidate of
  `MergeSchemaAnalyzer.get_candidate_schema_for_check` and the constraints of the data diff, without the diff nodes of the four schema kinds, in
  the branch view. It therefore can fail while the `BranchMerge` mutation accepts the merge, and pass while the
  merge is refused. One-time runs of the merge cases of the ordered steps found no case that failed the check. The
  check passed in two cases that the merge refuses: both branches add the same attribute with the same
  definition, and the branch changes an attribute that the default branch removed, where the Data Integrity check
  reports a conflict on the `SchemaAttribute` vertex. Its result on other data is not known.
- A merge in which one side renamed an attribute or a relationship and the other side changed its value is refused
  before any write (`RenamedFieldChangeDetector`): when the default branch renamed it and the branch changed its
  value on a node that the branch did not create, and when the branch renamed it and the default branch changed its
  value on a node where the diff holds a conflict on that field. The refusal names the field and the nodes, and
  says what to do.
- Merge: the check of the data diff before the first write names the attributes and relationships as the branch
  does, so it finds no constraint for a field that the default branch renamed; a node of the branch also holds such
  a field under its old name until the steps migrate it. A node of the branch whose value of such a unique
  attribute duplicates the value of a node of the default branch fails the final check, which validates the uniqueness
  constraint of the kind that the rename changes on every node, and the merge is rolled back instead of refused. Which other constraints of a renamed field the
  final check validates is not known.

## Schema Integrity result after a refused merge

A merge of a proposed change refused by a constraint of the data diff (`MergeConstraintsViolatedError`) records its
violations as a failure of the Schema Integrity validator. A merge refused by its schema changes or by a validation
of a schema change (`MergeSchemaChangesRefusedError`), and a merge that fails after its first write, record nothing
on the validator: the proposed change merge returns their message as its failed state. When a later pipeline or
Schema Integrity check finds nothing to check, `ObjectConflictValidatorRecorder.clear_failure` replaces a recorded
failure with a passing result. It replaces only a failure the validator completed before that run started, so a
merge refused while the run was in progress keeps its failure.

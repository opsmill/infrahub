# GraphQL contract: the pre-merge result

**Feature**: `ifc-3714-pre-merge-checks` | **Spec**: [spec.md](../spec.md) | **Data model**: [../data-model.md](../data-model.md)

The base of this contract is the static contract on `ifc-3714-before-merge-static-result` at
`5c81003379` (`backend/infrahub/graphql/static_before_merge/README.md` on that branch holds an
example query). A query written against the static contract keeps working. This file lists what
this feature adds, changes and removes.

## Query `InfrahubSchemaChangeBeforeMergeResult`

Unchanged signature: no argument; returns `InfrahubSchemaChangeImpact` or null for the branch of the
request. It needs an authenticated account.

Behaviour with stored results:

- null when the branch holds no result, and for the default branch;
- `status: RUNNING` with `stage` while a calculation waits for a worker or runs; no step and no
  validation of an earlier result is returned. The first stage is "Waiting for a worker to start
  the calculation";
- `status: FAILED` with `error` after a calculation that failed, for a stored running record whose
  calculation stopped (the error states that the calculation stopped), and for one that no worker
  started within the time of the setting `main.merge_failure_grace_period_seconds` (the error
  states that no worker started the calculation). A status that is not `RUNNING` does not go back
  to `RUNNING` until a new request;
- `status: DONE` otherwise. The result is refused when `refusals` is not empty, a step is
  `CONFLICT`, or a validation of a step or of `data_validations` did not pass.

Description to add (FR-018): a result that is not refused does not cover the conflicts on data,
which the Data check of the proposed change lists.

Description to add (FR-003): no validator of a proposed change holds the outcome of the schema
checks. A client that waits for the checks of a proposed change reads this query until `status` is
not `RUNNING`.

## Description changed: `refusals`

A refusal names a number of nodes and no node ID (FR-022). The static contract returns examples
that list node IDs in a refusal; a client must not read IDs from these texts.

## Mutation `SchemaChangeBeforeMergeResultCalculate`

Unchanged signature: `data: { branch: String! }`; returns `ok`, `started`, `task { id }`. It needs
an authenticated account and no other permission.

- the default branch, and a branch that does not exist, are refused;
- `started: true` with the task of the new calculation;
- `started: false` with the task of the running calculation while one runs for the branch;
- `started: false` with the task of the merge, or a null task, while the branch merges. The
  mutation is allowed while a merge runs.

## Fields added to `InfrahubSchemaChangeImpact`

```graphql
type InfrahubSchemaChangeImpact {
  # ... fields of the static contract ...

  """
  What a running calculation is doing, for example "Updating the diff of the branch".
  Null when the calculation is not running.
  """
  stage: String

  """
  For BEFORE_MERGE: the validations of the constraints that the data changes of the branch raise,
  which belong to no schema change. The result is refused when one did not pass.
  Empty for a staged impact.
  """
  data_validations(limit: Int, offset: Int): InfrahubSchemaChangeValidations!
}
```

`data_validations` returns the page type that `final_validations` of
`InfrahubSchemaChangeApplication` returns, with the same default and maximum page size. Its
validations have no `causes`; their `failing_nodes` go through the filter on the viewer's
permissions, with `total`, `count` and `hidden_count`.

## Description changed: `out_of_date`

For `BEFORE_MERGE`, true after any of:

- a schema change on the branch or on the default branch;
- a rebase of the branch;
- a staging or a discard of a schema change on the branch;
- a change of the selected branch of a conflict on a schema vertex.

A data change does not set it. Null while the calculation runs or when it failed.

## Steps and migration counts (FR-020)

`steps` returns one step for each schema change that the merge would apply: the steps with the
direction `DEFAULT_ON_BRANCH` first, then those with the direction `BRANCH_ON_DEFAULT`. A
`DEFAULT_ON_BRANCH` step has migrations and no validation.

`kind_counts` of a planned migration of a pre-merge result: for each kind, the number of nodes that
the merge would migrate, counted at `calculated_at` on the nodes that the merge runs the migration
on. A node created or changed after the calculation is not counted. Description to add to the
field.

A migration that cannot be counted has no `kind_counts` and a `kind_counts_unknown_reason`. A value
is added to that enumeration only if the existing four do not name a case that the tests find
(research R7).

## Field resolved with stored values: `target_version` of a step

- step of a pre-merge result with the direction `BRANCH_ON_DEFAULT` that applies an operation: the
  version it would get on the default branch;
- applied step of a merge with the direction `BRANCH_ON_DEFAULT`: the version of the copy on the
  default branch;
- null otherwise.

## Kept as deprecated

The types `CoreSchemaValidator` and `CoreSchemaCheck` stay, with their generated queries, mutations
and filter types (FR-016). Their descriptions state that they are deprecated and name
`InfrahubSchemaChangeBeforeMergeResult`. Their queries return no node after the upgrade.

## Merge application with no step

`InfrahubSchemaChangeMergeApplication`, and `merge_application` of a pre-merge result, can return an
application with the status `REFUSED`, the text of the refusal in `error` and no step. A merge of a
branch with no schema change that is refused for a conflict on data or a violated data-diff
constraint stores it (FR-014). When a new merge of the branch deletes the application during the
read, `steps` returns the error that the record is no longer available, not an empty page.

## Removed

- the text "This build returns example results" from the descriptions of the query and of the
  mutation.

## Not part of this contract

- no field on `CoreProposedChange`;
- no `force` argument;
- `data_changed` stays null for `BEFORE_MERGE`.

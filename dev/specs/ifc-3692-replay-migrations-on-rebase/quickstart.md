# Quickstart: verify the rebase with ordered schema changes

**Date**: 2026-12-22 | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md)

This guide lists the scenarios that prove the feature, the test level of each and the command
that runs it. The records and statuses that a scenario reads are in
[data-model.md](data-model.md), and the query in
[contracts/schema-change-rebase.graphql](contracts/schema-change-rebase.graphql).

## Prerequisites

- `uv sync --all-groups`
- A running Docker daemon. The component tests and the integration tests start Neo4j and the
  other services through testcontainers.
- Run one Docker-backed test session at a time, and run only the test files of the pull
  request that changed.

## Commands

```bash
# Unit tests of the rebase components
uv run pytest backend/tests/unit/core/rebase

# Component tests of the rebase, against Neo4j
uv run pytest backend/tests/component/core/rebase

# The tests of each class of the merge that changed.
# Name the test files of the changed class; do not run the whole directory.
uv run pytest backend/tests/unit/core/merge/<test file> backend/tests/component/core/merge/<test file>

# Integration tests with the full stack
uv run pytest backend/tests/integration/schema_lifecycle -k rebase

# Before a push
uv run invoke format
uv run invoke lint
uv run invoke docs.validate
```

The new GraphQL query changes generated files. Regenerate them and commit the result:

```bash
uv run invoke schema.generate-graphqlschema
cd frontend/app && pnpm codegen && pnpm codegen:graphql
```

## Scenarios

### 1. A rebase with schema changes on both sides (User Story 1, scenario 1)

Level: component, then integration.

1. Create a branch. Load two schema files on the branch and two on the default branch. Create
   nodes on the default branch after the branch was created, and create and change nodes on the
   branch.
2. Rebase the branch.
3. Expected:
   - the branch is `OPEN`, and its `branched_from` is the rebase time;
   - `InfrahubSchemaChangeRebaseApplication(branch: "<branch>")` returns one application with the
     status `APPLIED` and four applied steps, the default branch's first. Its `target_branch` is
     the branch and its `source_branch` the default branch;
   - each node holds the values of the node table of FR-006;
   - no edge of the branch holds the property `rebase_previous_from`;
   - `rebase_started_at` and `status_before_rebase` of the branch are null.

### 2. A rebase with no schema change on either side (SC-008)

Level: component.

1. Create a branch. Change one value twice on it, and change another node on the default branch.
2. Rebase the branch.
3. Expected: the branch is `OPEN`, the query returns null, no edge of the branch holds the stored
   start time, and the edge of the first value is deleted.

`backend/tests/query_benchmark/test_branch_rebase_passes.py` measures the passes of this rebase at the
sizes of run 4, 400,000 edges included. It does not run in CI, and one run takes about 7 minutes.
[plan.md](plan.md), "PR 3", gives the times.

### 3. The branch keeps its stored schema (User Story 1, scenario 3)

Level: component.

1. Load a schema file on a branch. Make no schema change on the default branch.
2. Read the stored schema of the branch, with the IDs of its elements. Rebase. Read it again.
3. Expected: both reads are identical.

### 4. A rename on the default branch (FR-014)

Level: component, one case for a kind, an attribute and a relationship.

1. Rename the element on the default branch after the branch was created. The branch makes no
   conflicting change. One case has a branch whose `human_friendly_id` names the renamed
   attribute.
2. Rebase the branch.
3. Expected: the rebase succeeds, and the branch's nodes hold their values under the new name.

### 5. Each refusal leaves the branch unchanged (SC-006)

Level: component, one test for each refusal:

- each refusal of the plan (FR-002);
- each case and direction of FR-004, with the removed kind that has relationships;
- the default branch renamed an attribute whose value the branch changed: refused whatever the
  selection, and accepted after the value was set back on the branch;
- the branch renamed an attribute whose value the default branch changed (FR-003): refused with no
  selection and with the default branch selected, and accepted with the branch selected. A merge of the
  rebased branch then gives the branch's value to the default branch;
- a schema conflict with no selection, with the default branch selected, and with the branch
  selected (FR-003): the first two are refused and the third is accepted;
- a node that the branch created and that breaks a constraint that the default branch added
  (FR-013);
- the default branch removed an attribute that the branch changed (run 5).

Expected for each refusal:

- the data, the schema, the `branched_from` and the status of the branch equal those before the
  rebase;
- the query returns an application with the status `REFUSED`, and its `error` is the text that
  the mutation returned;
- the text names what the user does next.

### 6. A failure at each step position (SC-003)

Level: component, one case for each of the four steps of scenario 1, and one for the final check.

1. Run scenario 1 with a migration that fails in the chosen step.
2. Expected:
   - the data, the schema, the `branched_from` and the status of the branch equal those before
     the rebase. One node of the test changed a value twice on the branch, and the edge of its
     first value is still stored;
   - the application reads `ROLLED_BACK`; the steps before the failed one read `ROLLED_BACK`, the
     failed one `FAILED`, and the later ones `NOT_REACHED`;
   - no edge of the branch holds the stored start time;
   - a write of a node on the branch succeeds;
   - a second rebase with no failure succeeds, and the branch then holds one application, with
     the status `APPLIED`.

### 7. A rebase that stopped (FR-009)

Level: component. The test stops the rebase by raising an error that the rollback does not catch,
at each of these points, and releases nothing:

- after the status is set and before the gate: no application;
- for a rebase with no step, between two batches of the move: no application, a part of the edges
  moved. The stopped rebase is restored;
- for a rebase with no step, after its move and during the removal of the stored start times: no
  application, `branched_from` moved. The stopped rebase is finished;
- between two batches of the move: application `running`, a part of the edges moved;
- after the move and during a step: application `running`;
- after the first closing transaction and during the deletion of the closed edges or the removal
  of the stored start times: application `applied`.

For each point, two cases:

1. The next rebase of the branch. Expected: the stopped rebase is ended first (status restored,
   rolled back, or finished), and the new rebase succeeds.
2. The ender of stopped rebases, as the watcher calls it. Expected: the same end state, and the
   branch is `OPEN` when the stopped rebase was finished, or has its status from before otherwise. A
   finished branch keeps `NEED_UPGRADE_REBASE` when that was its status before the rebase, because no
   graph migration follows.

Unit tests cover the state that `RebaseGate` reads from the lock and the start time of the
rebase: an active worker holds the lock, a worker that is not active holds it before and after
the grace period, and the lock is absent.

### 8. Requests during a rebase (User Story 2, scenario 3)

Level: functional, with a rebase paused between two batches of the move, and component for the merges.

- A data write and a schema load on the branch are refused with the error type of `NEED_REBASE` and a
  text that names the rebase.
- `BranchMerge` and the merge of a proposed change from the branch are refused.
- `BranchRebase` is refused: a rebase of the branch is running.
- `BranchDelete` is refused. It is also refused after the rebase stopped, and accepted after the
  stopped rebase was ended.

### 9. A rebase, then a merge (SC-005)

Level: integration.

1. Run scenario 1, and both accepted cases of acceptance scenario 5 of User Story 1.
2. Merge the branch.
3. Expected: the merge is accepted, its plan holds no step for a schema change that the rebase
   applied, and the default branch holds the expected values.

### 10. Deletion of a rebased branch (SC-007)

Level: component.

1. Rebase a branch that has no schema change of its own over a default branch that has one.
2. Delete the branch.
3. Expected: no application of the type `rebase`, no step, no migration record and no validation
   record of the branch is left, and the default branch's schema change is unchanged.

### 11. The two defects of a schema load on a branch (FR-015, FR-016)

Level: component. Each case runs twice: on the branch, and on the same branch after a rebase,
where every edge of the branch starts at the same time.

- Change the kind of an attribute from Text to TextArea on a branch, for a node that existed on
  the default branch. Expected: the node manager and a GraphQL query return the value that the
  node had.
- Change the value of an attribute on a branch, then rename the attribute on the branch.
  Expected: the renamed attribute has one active value edge on the branch, and both reads return
  the branch's value. The same test covers the protected flag. It also covers an attribute whose
  inherited owner and source the branch replaced with two owners and two sources: the renamed
  attribute has the two new owners and the two new sources, and not the inherited ones.

### 12. A branch that was open at the upgrade (User Story 3)

Level: component, then integration.

1. Build a branch with the status `NEED_UPGRADE_REBASE` whose schema, and the default branch's
   schema, changed before the upgrade.
2. Rebase the branch, then merge it.
3. Expected: the steps of the rebase are in the order of FR-010; the merge plans steps only for
   the branch's own built schema changes; the two-attribute exchange of names is refused before
   any write.

## Scenarios of each pull request

[plan.md](plan.md), "Delivery order", describes the five pull requests.

- PR 1: scenario 11, and the removed kind of scenario 5.
- PR 2: the tests of the merge, of the pre-merge calculation and of the staged apply, with no
  change to their assertions except the names of the renamed fields and the order of the writes of
  a merge that a validation refuses.
- PR 3 is divided into two pull requests:
  - the first holds the tests of the four passes and of the state of a rebase, and no scenario, because
    no flow calls them yet;
  - the second holds scenario 2, scenario 8, and the points of scenario 7 that have no application.
- PR 4: scenarios 1, 3, 4, 5, 6, 9 and 10, and the points of scenario 7 that have an
  application.
- PR 5: scenario 12.

## Local tests of the runs of the specification

The files `backend/tests/component/core/**/test_local_ifc3692_*.py` hold the five runs of the
specification. They are not committed. They are the starting point for scenarios 4, 5 and 11,
after their printed observations are replaced by assertions and their own Cypher seeds by the
node API where the size of the data allows it.

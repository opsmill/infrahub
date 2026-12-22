# Quickstart: validate the ordered schema changes at merge

**Spec**: [spec.md](spec.md) | **Data model**: [data-model.md](data-model.md) |
**Contracts**: [contracts/](contracts/)

This guide lists the commands that prove the feature works. The test paths are the ones that
[tasks.md](tasks.md) creates.

## Prerequisites

- A running Docker daemon. The component and integration tests start Neo4j and the other services
  through testcontainers.
- `uv sync --all-groups`
- Run the Docker-backed suites one at a time: they share one database.

## 1. The pieces without a database

```bash
uv run pytest backend/tests/unit/core/schema_change/replay
uv run pytest backend/tests/unit/core/merge
uv run pytest backend/tests/unit/core/migrations/schema/test_node_scope.py
```

Expected: the planner tests cover each left-out reason and each refusal of
[research.md](research.md), R5, in both directions. The unit tests of the before-merge result
(`backend/tests/unit/core/schema_change/before_merge`) moved to a following pull request with
Phase 8.

## 2. The records and the queries

```bash
uv run pytest backend/tests/component/core/schema_change
uv run pytest backend/tests/component/core/migrations/schema/test_migration_node_scope_resolver.py
uv run pytest backend/tests/component/core/migrations/schema/test_migration_node_scope.py
uv run pytest backend/tests/component/core/migrations/schema/test_migration_given_schema.py
uv run pytest backend/tests/component/core/test_branch_create_during_merge.py
uv run pytest backend/tests/component/core/diff/merge/test_merge_without_schema_vertices.py
uv run pytest backend/tests/component/core/test_rebase_schema_change_records.py
uv run pytest backend/tests/component/core/merge
uv run pytest backend/tests/unit/core/graph/test_graph_version.py
```

Expected: after the graph merge of a branch that changed its schema, the default branch has no
new edge on a `SchemaNode`, `SchemaGeneric`, `SchemaAttribute` or `SchemaRelationship` vertex.

## 3. User Story 1: merge and view what the merge ran

```bash
uv run pytest backend/tests/functional/schema_change/test_merge_ordered_schema_changes.py
uv run pytest backend/tests/functional/schema_change/test_merge_schema_change_bugs.py
uv run pytest backend/tests/functional/schema_change/test_merge_step_failure.py
uv run pytest backend/tests/functional/schema_change/test_rebase_then_merge_schema_changes.py
uv run pytest backend/tests/functional/schema_change/test_merge_schema_property_conflicts.py
uv run pytest backend/tests/functional/schema_change/test_merge_final_check.py
uv run pytest backend/tests/integration/schema_lifecycle/test_number_pool_branch_merge.py
uv run pytest backend/tests/functional/proposed_change/test_schema_integrity_with_ordered_merge.py
uv run pytest backend/tests/functional/merge/test_merge_rename_refusals.py
```

Expected, for `test_merge_rename_refusals.py`: through the `BranchMerge` mutation, the text of a
data conflict for a conflict on a node, the two messages of FR-034 for a value changed on a field
that the other branch renamed, the two texts of FR-036 for a relationship added to a kind that the
other side renamed, and the refusal of an attribute that the default branch renamed on a kind that
the branch renamed. Each of these merges is refused before any write, and the default branch is
unchanged. One more scenario merges: a node that the branch created holds its value under the
name that the default branch gave the attribute. The refusals of FR-021 for an attribute or a
relationship that both branches renamed are in `test_merge_ordered_schema_changes.py`. The
scenarios that rebase after a rename run with IFC-3697.

Expected, for acceptance scenario 1:

- the default branch's schema and data equal the expected result;
- this query on the default branch returns, under each of the four schema changes, one step whose
  application has the type `MERGE`; the four steps have the positions 0 to 3 of the same
  application:

```graphql
query {
  InfrahubSchemaChange {
    edges {
      node {
        name
        steps {
          count
          edges {
            node {
              position
              direction
              status
              at
              summary
              left_out_operations { reason operation { operation_type kind element_name } }
              migrations { edges { node { migration_name status } } }
              application {
                id
                type
                status
                source_branch
                final_validations { edges { node { constraint_name result } } }
              }
            }
          }
        }
      }
    }
  }
}
```

Expected, for `backend/tests/component/core/merge/test_orchestrator_step_failure.py` (in the run
of `component/core/merge` above): with a failing double at each step in turn, at the final
check and at the write of the copies, the default branch after the merge equals the default branch before it, the `updated_at`
and `updated_by` of every vertex included (SC-004), and the application is `ROLLED_BACK`. For
`test_merge_step_failure.py`: the `BranchMerge` mutation returns the text of `MergeFailedError`
with the reason of the failed part (FR-032).

## 4. User Story 2: view what a merge would run

Moved to a following pull request with Phase 8 (owner, 2026-12-07): the three test modules below,
the mutation and the query do not exist in this pull request.

```bash
uv run pytest backend/tests/component/graphql/mutations/test_schema_change_before_merge.py
uv run pytest backend/tests/component/graphql/queries/test_schema_change_before_merge.py
uv run pytest backend/tests/functional/schema_change/test_before_merge_result.py
```

By hand, against a local instance (`uv run invoke dev.start`), on a branch that makes `serial`
mandatory while the default branch holds a device without a serial:

```graphql
mutation {
  SchemaChangeBeforeMergeResultCalculate(data: { branch: "make-serial-mandatory" }) {
    ok
    started
    task { id }
  }
}
```

Then, with the branch `make-serial-mandatory` selected for the request:

```graphql
query {
  InfrahubSchemaChangeBeforeMergeResult {
    calculated_at
    out_of_date
    steps {
      edges {
        node {
          status
          summary
          validations {
            edges {
              node {
                constraint_name
                path
                result
                failing_nodes { total count hidden_count edges { node { id kind display_label detail } } }
              }
            }
          }
        }
      }
    }
  }
}
```

Expected: one step with the status `WOULD_FAIL`, one validation with the result `FAILED`, a
`total` of 1 and the device's ID. A merge of the branch is then refused, and the default branch is
unchanged.

## 5. Recovery after a worker stops

```bash
uv run pytest backend/tests/integration_docker/test_merge_step_kill_recovery.py
```

Expected: after `infrahub recover merge`, the default branch equals its state before the merge,
and the merge's application is `ROLLED_BACK`. A worker that stops after the copies are written and
before `MERGED` is not tested here: the window is one write long. T058 tests at component tier
that `MergeFailureRecoverer` undoes the copies of an `applied` application.

## 6. A refused merge of a proposed change

Not written: T097 is skipped for now (owner, 2026-12-07), so the module below does not exist.

```bash
uv run pytest -c tests/e2e/pytest.ini tests/e2e/proposed-changes/test_schema_change_refused_merge.py -s --pdb
```

Expected: the merge is refused with the schema change, the constraint and the number of failing
nodes. The Checks tab is not asserted, because the Schema Integrity check keeps its calculation.

## 7. Checks before a push

```bash
uv run invoke format
uv run invoke lint
uv run invoke schema.generate-graphqlschema
(cd frontend/app && pnpm codegen)
uv run invoke docs.validate
```

Expected: no change in the working tree after the two generation commands, once their output is
committed.

## 8. The duration of a merge (SC-007)

```bash
uv run pytest backend/tests/benchmark/intensive/test_merge_schema_changes.py --benchmark-only
```

Run it on this branch and on the commit before the feature, and put both tables in the pull
request, with the name of the slowest part. The duration of each part is measured on this branch
only.

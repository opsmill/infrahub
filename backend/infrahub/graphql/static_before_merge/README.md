# Static before-merge results

On this branch, the query `InfrahubSchemaChangeBeforeMergeResult` and the mutation
`SchemaChangeBeforeMergeResultCalculate` return example data, for front-end work, until the backend
calculates the pre-merge schema checks. The shape of the responses is the final one: a query
written against this branch keeps working once the real calculation replaces the examples.

## Pick a result with the branch name

Send the query on a branch whose name contains one of these keywords. The first keyword in this
order that the name contains picks the result:

| Branch name contains | Result |
| --- | --- |
| (the default branch) | `null` |
| `no-result` | `null`: no result was calculated |
| `merge-refused` | the main result, and a `REFUSED` `merge_application` whose steps are `NOT_REACHED` |
| `merge-running` | the main result, and a `RUNNING` `merge_application`: steps `APPLIED`, `RUNNING`, `WAITING`; in the running step, two migrations `RUNNING`, one `APPLIED` and one `WAITING` |
| `refused` | one refusal of the merge as a whole in `refusals`, steps `PASSES`, `CONFLICT` (with its `error`) and `NOT_CHECKED` |
| `running` | status `RUNNING`, no step, `out_of_date: null`; the mutation returns `started: false` |
| `out-of-date` | the main result with `out_of_date: true` |
| `passes` | three steps `PASSES`, every validation `PASSED` |
| anything else | the main result |

The main result has four steps:

1. `WOULD_FAIL`: a failed validation with 37 failing nodes, 12 of them returned (two pages at the
   default page size), 2 hidden, and one node without a display label.
2. `PASSES`: a planned migration with node counts, a planned migration whose count is not known
   (`kind_counts_unknown_reason`), stated and derived causes, and one operation left out.
3. `WOULD_FAIL`: a planned migration that deletes 45 nodes, and a validation that could not run
   (`ERROR`).
4. `SKIPPED`: every operation left out.

## Example query

```graphql
query BeforeMergeResult {
  InfrahubSchemaChangeBeforeMergeResult {
    id
    impact_type
    status
    calculated_at
    out_of_date
    refusals
    merge_application {
      id
      type
      status
      error
      steps {
        count
        edges { node { position status summary migrations { count edges { node { migration_name status } } } } }
      }
    }
    steps {
      count
      edges {
        node {
          id
          position
          direction
          status
          summary
          target_version
          error
          schema_change { id name version branch status }
          left_out_operations { reason operation { position operation_type kind section element_name } }
          migrations {
            count
            edges {
              node {
                migration_name
                path
                status
                kind_counts { kind node_count deleted_count }
                kind_counts_unknown_reason
                causes { cause position }
              }
            }
          }
          validations {
            count
            edges {
              node {
                constraint_name
                path
                result
                error
                causes { cause position }
                failing_nodes(limit: 10, offset: 0) {
                  total
                  count
                  hidden_count
                  edges { node { id kind display_label detail } }
                }
              }
            }
          }
        }
      }
    }
  }
}
```

```graphql
mutation CalculateBeforeMergeResult {
  SchemaChangeBeforeMergeResultCalculate(data: { branch: "add-serial" }) {
    ok
    started
    task { id }
  }
}
```

## Limits of the examples

- Node IDs are made up, so a link to a failing node opens nothing.
- Kind names (`InfraDevice`, `InfraCircuitLegacy`, `InfraPlatform`) come from the demo schema in
  `models/base`; an instance without that schema has no such kinds.
- The task ID that the mutation returns does not exist.
- `hidden_count` is fixed and does not depend on the viewer's permissions.
- `data_changed` is always `null` for a before-merge result.

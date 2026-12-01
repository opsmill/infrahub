# GraphQL Contract: Background Flows in the Tasks View

**Feature**: [spec.md](../spec.md) | **Data model**: [data-model.md](../data-model.md)

All changes are additive. Existing queries return the same result when the new arguments are not used. `schema/schema.graphql` and the frontend types are regenerated after the change.

## New enum

```graphql
enum WorkflowType {
  INTERNAL
  CORE
  USER
}
```

## `InfrahubTask` (changed)

Two new optional arguments:

```graphql
InfrahubTask(
  # existing arguments unchanged:
  branch: String, ids: [String], limit: Int, log_limit: Int, log_offset: Int,
  offset: Int, q: String, related_node__ids: [String], state: [StateType], workflow: [String],
  # new:
  workflow_type: [WorkflowType]
  expected_start_after: DateTime
): Tasks!
```

| Argument | When omitted or empty | When set |
|---|---|---|
| `workflow_type` | Same runs as today (the `infrahub.app` tag is required). | Runs whose workflow-type tag is one of the values. The `infrahub.app` tag is not required. Combines with every other argument using AND. |
| `expected_start_after` | No time limit. | Runs whose expected start time is at or after the value. Includes runs cancelled before they started. |

`count` uses the same filter as `edges`.

## Task node (changed)

`TaskNodeInterface`, and so every concrete task node type, gets:

```graphql
workflow_type: WorkflowType   # null when the run has no workflow-type tag
```

## `InfrahubTaskScheduledWorkflows` (new)

```graphql
type ScheduledWorkflowRun {
  id: String!
  state: StateType!
  expected_start_time: DateTime
  start_time: DateTime
}

type ScheduledWorkflow {
  name: String!
  workflow_type: WorkflowType!
  schedules: [String!]!         # cron expressions of the active deployment schedules
  paused: Boolean!
  latest_run: ScheduledWorkflowRun
  failed_count: Int!            # FAILED + CRASHED in the window
  cancelled_count: Int!         # CANCELLED in the window
  window_start: DateTime!       # start of the 24-hour window, UTC
}

type ScheduledWorkflows {
  edges: [ScheduledWorkflow!]!
  count: Int!
}

type Query {
  """Return one summary for each scheduled workflow, covering the last 24 hours."""
  InfrahubTaskScheduledWorkflows: ScheduledWorkflows!
}
```

- No arguments. The list has fewer than 20 items, so it has no pagination.
- Access: same rules as `InfrahubTask` (FR-011).
- Errors: if Prefect cannot be reached, the query fails in the same way as `InfrahubTask` does today.

## Example: drill-down from a summary row

```graphql
query ScheduledFlowRuns($name: String!, $since: DateTime!, $limit: Int, $offset: Int) {
  InfrahubTask(
    workflow: [$name]
    workflow_type: [INTERNAL]
    expected_start_after: $since
    limit: $limit
    offset: $offset
  ) {
    count
    edges { node { id title state workflow workflow_type start_time } }
  }
}
```

`$since` is the `window_start` value from the summary.

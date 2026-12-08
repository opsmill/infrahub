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

Three new optional arguments:

```graphql
InfrahubTask(
  # existing arguments unchanged:
  branch: String, ids: [String], limit: Int, log_limit: Int, log_offset: Int,
  offset: Int, q: String, related_node__ids: [String], state: [StateType], workflow: [String],
  # new:
  workflow_type: [WorkflowType]
  expected_start_after: DateTime
  expected_start_before: DateTime
): Tasks!
```

| Argument | When omitted or empty | When set |
|---|---|---|
| `workflow_type` | Same runs as today (the `infrahub.app` tag is required). | Runs whose workflow-type tag is one of the values. The `infrahub.app` tag is not required. When the values are every workflow type, every run, also the runs with no workflow-type tag. Combines with every other argument using AND. |
| `expected_start_after` | No time limit. | Runs whose expected start time is at or after the value. Includes runs cancelled before they started. |
| `expected_start_before` | No time limit. | Runs whose expected start time is at or before the value. Leaves out the runs that Prefect plans in advance. |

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
  state: StateType             # null when the task manager returns the run without a state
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
  window_end: DateTime!         # end of the window: the time of the summary rounded down to the minute, UTC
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
query ScheduledFlowRuns($name: String!, $since: DateTime!, $until: DateTime!, $limit: Int, $offset: Int) {
  InfrahubTask(
    workflow: [$name]
    workflow_type: [INTERNAL]
    expected_start_after: $since
    expected_start_before: $until
    limit: $limit
    offset: $offset
  ) {
    count
    edges { node { id title state workflow workflow_type start_time } }
  }
}
```

`$since` and `$until` are the `window_start` and `window_end` values from the summary, so the list covers the same period as the counts.

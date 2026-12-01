# Quickstart: Validate Background Flows in the Tasks View

**Feature**: [spec.md](spec.md) | **Contract**: [contracts/graphql.md](contracts/graphql.md)

## Prerequisites

- A local stack with a task worker: `uv run invoke dev.start`.
- Wait at least 3 minutes after startup, so that the every-minute flows (`git_repositories_sync`, `clean-up-deadlocks`, `merge-watcher`) have runs.
- Log in as any account that can open the Tasks view (no special permission is needed, FR-011).

## Automated checks

```bash
uv run pytest backend/tests/unit/task_manager/flow_run/ backend/tests/unit/graphql/queries/test_task.py
```

```bash
uv run pytest backend/tests/component/graphql/queries/test_task.py
```

```bash
cd frontend/app && pnpm test -- src/entities/tasks
```

## Scenario 1: the default list is unchanged (User Story 3)

1. Open `/tasks` with no filter.
2. Expected: no run of `git_repositories_sync`, `clean-up-deadlocks` or another scheduled flow appears. The count is the same as on `stable` with the same data.
3. GraphQL check: `InfrahubTask { count }` returns the same count before and after the change.

## Scenario 2: filter by workflow type (User Story 1)

1. In the Tasks filters, set "Workflow type" to "Internal".
2. Expected: runs of `git_repositories_sync` and `clean-up-deadlocks` appear, each with its state, start time and the type "Internal".
3. Also set the state filter to "Completed". Expected: only completed internal runs remain.
4. Open one run. Expected: the task details page shows its logs.
5. Clear the workflow type. Expected: the list returns to the result of Scenario 1.

## Scenario 3: scheduled-flow summary (User Story 2)

1. Open the "Scheduled flows" tab (`/tasks/scheduled`).
2. Expected: one row for each scheduled flow in the catalogue, each with a cron schedule, the latest run state and time, and failed and cancelled counts. The daily flows (`anonymous_telemetry_send`, `webhook-configure`) may show "No run yet" on a new stack.
3. Select the `clean-up-deadlocks` row. Expected: the run list is filtered to that flow and to the last 24 hours.

## Scenario 4: a stalled flow is visible (edge case on cancelled runs)

1. Make one `clean-up-deadlocks` run hang. For example, add a long `asyncio.sleep` to the flow on a local branch, then restart the task worker.
2. Wait 3 minutes.
3. Expected: in the summary, the `cancelled_count` of `clean-up-deadlocks` grows by about one each minute, and the row is shown as failing. In the drill-down list, the cancelled runs appear even though they never started.
4. Remove the change and restart the worker.

## Scenario 5: GraphQL contract

Run the example query from [contracts/graphql.md](contracts/graphql.md) in the GraphQL sandbox (`/graphql`), with `$name` = `clean-up-deadlocks` and `$since` = the `window_start` value from `InfrahubTaskScheduledWorkflows`. Expected: `count` > 0, and every node has `workflow_type: INTERNAL`.
